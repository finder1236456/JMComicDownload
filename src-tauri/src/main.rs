#![windows_subsystem = "windows"]
mod bridge;
mod desktop;
#[cfg(target_env = "gnu")]
mod loader;
mod runtime;
use bridge::Worker;
use desktop::*;
use serde_json::{json, Value};
use std::{
    fs::{self, File, OpenOptions},
    io::Write,
    os::windows::fs::OpenOptionsExt,
    path::PathBuf,
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
};
use tauri::{Manager, State, WebviewUrl, WebviewWindowBuilder};
use windows_sys::Win32::{System::Performance::*, UI::WindowsAndMessaging::*};

type Watch = Arc<Mutex<Option<tauri::ipc::Channel<Value>>>>;
#[tauri::command]
fn watch(host: State<Arc<Host>>, channel: tauri::ipc::Channel<Value>) {
    *host.watch.lock().unwrap() = Some(channel)
}
struct Host {
    tray: AtomicBool,
    dirs: Mutex<std::collections::HashSet<String>>,
    watch: Watch,
    downloads: Mutex<String>,
    root: PathBuf,
    bench: bool,
    stopping: AtomicBool,
    worker: Mutex<Option<Result<Arc<Worker>, String>>>,
    log: Mutex<Option<File>>,
}
impl Host {
    fn mark(&self, name: &str) {
        if let Some(out) = self.log.lock().unwrap().as_mut() {
            let mut tick = 0;
            let mut freq = 0;
            unsafe {
                QueryPerformanceCounter(&mut tick);
                QueryPerformanceFrequency(&mut freq);
            }
            let _ = writeln!(out, "{} {}", name, tick as f64 / freq as f64);
        }
    }
    fn worker(&self) -> Result<Arc<Worker>, String> {
        let mut lock = self.worker.lock().unwrap();
        if self.stopping.load(Ordering::Acquire) {
            return Err("正在退出".into());
        }
        lock.get_or_insert_with(|| {
            self.mark("prepare");
            let w =
                Worker::start(&self.root, self.watch.clone(), self).map_err(|e| e.to_string())?;
            self.mark("spawn");
            if w.call(
                "hello",
                json!({"downloads":*self.downloads.lock().unwrap()}),
            )?["v"]
                != 1
            {
                return Err("不兼容的后台版本".into());
            }
            self.mark("hello");
            Ok(Arc::new(w))
        })
        .clone()
        .inspect_err(|e| {
            if self.bench {
                let _ = fs::write(self.root.join("worker-error.txt"), e);
            }
        })
    }
    fn stop(&self) {
        self.stopping.store(true, Ordering::Release);
        if let Some(Ok(w)) = self.worker.lock().unwrap().take() {
            w.stop()
        }
    }
}
#[tauri::command]
fn benchmark(host: State<Arc<Host>>) -> bool {
    host.bench
}
#[tauri::command]
fn mark(host: State<Arc<Host>>, stage: String) {
    if matches!(stage.as_str(), "paint" | "ready" | "input") {
        host.mark(&stage)
    }
}
#[tauri::command]
async fn query(
    app: tauri::AppHandle,
    host: State<'_, Arc<Host>>,
    method: String,
    params: Value,
) -> Result<Value, String> {
    if !matches!(
        method.as_str(),
        "tasks.list"
            | "tasks.add"
            | "tasks.action"
            | "tasks.preview"
            | "deletion.preview"
            | "deletion.files"
            | "deletion.confirm"
            | "cover.get"
            | "discover.tags"
            | "discover.categories"
            | "discover.list"
            | "discover.cover"
            | "preferences.get"
            | "preferences.set"
            | "cache.info"
            | "cache.clear"
    ) {
        return Err("不支持的操作".into());
    }
    let host = host.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        if matches!(method.as_str(), "tasks.add" | "preferences.set") {
            authorize(&host, &params)?;
        }
        let response = host.worker()?.call(&method, params)?;
        if method == "preferences.get" {
            let mut dirs = host.dirs.lock().unwrap();
            for path in [&response["path"], &response["last"]["path"]] {
                if let Some(s) = path.as_str() {
                    dirs.insert(s.to_owned());
                }
            }
        }
        if matches!(method.as_str(), "preferences.get" | "preferences.set") {
            let tray = response["tray"].as_bool().unwrap_or(false) && !host.bench;
            if let Some(t) = app.tray_by_id("center") {
                t.set_visible(tray).map_err(|e| e.to_string())?;
                host.tray.store(tray, Ordering::Release);
            }
        }
        Ok(response)
    })
    .await
    .map_err(|e| e.to_string())?
}
#[tauri::command]
async fn reconnect(host: State<'_, Arc<Host>>) -> Result<(), String> {
    let h = host.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let mut lock = h.worker.lock().unwrap();
        if let Some(Ok(w)) = lock.as_ref() {
            if w.call("hello", Value::Null).is_ok() {
                return Ok(());
            }
            w.stop();
        }
        *lock = None;
        drop(lock);
        h.worker().map(|_| ())
    })
    .await
    .map_err(|e| e.to_string())?
}
fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}
fn alert(msg: &str, buttons: u32) -> i32 {
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            wide(msg).as_ptr(),
            wide("JMComicDownload").as_ptr(),
            buttons,
        )
    }
}
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use windows_sys::Win32::{
    Foundation::{WAIT_OBJECT_0, WAIT_TIMEOUT},
    System::Threading::{
        CreateEventW, OpenEventW, SetEvent, WaitForSingleObject, EVENT_MODIFY_STATE,
    },
};

// A tray icon also has a hidden HWND. Window titles cannot identify the main
// window reliably. Route activation to the owner of this profile's lock.
fn event_name(root: &std::path::Path) -> Vec<u16> {
    use sha2::{Digest, Sha256};
    wide(&format!(
        r"Local\JMComicDownload-{:x}",
        Sha256::digest(root.to_string_lossy().to_lowercase().as_bytes())
    ))
}
fn activation_event(root: &std::path::Path) -> std::io::Result<OwnedHandle> {
    unsafe {
        let event = CreateEventW(std::ptr::null(), 0, 0, event_name(root).as_ptr());
        if event.is_null() {
            return Err(std::io::Error::last_os_error());
        }
        Ok(OwnedHandle::from_raw_handle(event))
    }
}
fn notify_instance(root: &std::path::Path) -> bool {
    let name = event_name(root);
    for _ in 0..30 {
        unsafe {
            let event = OpenEventW(EVENT_MODIFY_STATE, 0, name.as_ptr());
            if !event.is_null() {
                let handle = OwnedHandle::from_raw_handle(event);
                return SetEvent(handle.as_raw_handle()) != 0;
            }
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
    false
}
fn ensure_webview(
    diagnostic: bool,
    available: impl Fn() -> bool,
    install: impl FnOnce() -> std::io::Result<()>,
) -> Result<(), String> {
    if available() {
        return Ok(());
    }
    if diagnostic {
        return Err("WebView2 不可用".into());
    }
    // The GUI host has no console or window yet. The single-instance lock
    // prevents a second launch from starting another silent installation.
    let result = install();
    if available() {
        return Ok(());
    }
    let reason = result
        .err()
        .map(|e| e.to_string())
        .unwrap_or_else(|| "安装后仍未检测到运行环境".into());
    Err(format!(
        "WebView2 自动安装失败。{reason}\n请检查网络和系统安装权限后重新打开应用。"
    ))
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let local = PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or("找不到本地应用目录")?);
    let flag = std::env::args().nth(1);
    let test = flag.as_deref() == Some("--self-test");
    let bench = test || flag.as_deref() == Some("--benchmark");
    let root = local.join(if bench {
        "JMComicDownload-Benchmark"
    } else {
        "JMComicCenter"
    });
    runtime::mkdir(&root)?;
    let name = if bench {
        "JMComicDownload · Benchmark"
    } else {
        "JMComicDownload"
    };
    let lock_path = root.join("center.lock");
    let mut lock = match OpenOptions::new()
        .create_new(true)
        .write(true)
        .share_mode(0)
        .custom_flags(0x04000000)
        .open(&lock_path)
    {
        Ok(f) => f,
        Err(e) => {
            if notify_instance(&root) {
                return Ok(());
            }
            return Err(format!("历史库被锁定，请检查其他版本是否已打开。{e}").into());
        }
    };
    let wake = activation_event(&root)?;
    writeln!(
        lock,
        "{}\nJMComicDownload.exe\n{}",
        std::process::id(),
        std::env::var("COMPUTERNAME").unwrap_or_default()
    )?;
    let log = if bench {
        Some(File::create(root.join("perf.log"))?)
    } else {
        None
    };
    let host = Arc::new(Host {
        tray: false.into(),
        dirs: Default::default(),
        watch: Default::default(),
        downloads: Mutex::new(String::new()),
        root: root.clone(),
        bench,
        worker: Mutex::new(None),
        stopping: false.into(),
        log: Mutex::new(log),
    });
    host.mark("rust");
    #[cfg(target_env = "gnu")]
    loader::init(&root)?;
    ensure_webview(
        bench,
        || tauri::webview_version().is_ok_and(|v| !v.is_empty() && v != "0.0.0.0"),
        || runtime::install_webview(&root),
    )?;
    if test {
        let result = host.worker()?.call("selftest", Value::Null);
        host.stop();
        fs::write(root.join("self-test.json"), serde_json::to_vec(&result)?)?;
        result?;
        return Ok(());
    }
    let app = tauri::Builder::default()
        .manage(host.clone())
        .invoke_handler(tauri::generate_handler![
            query,
            benchmark,
            mark,
            watch,
            reconnect,
            choose_directory,
            folder_open,
            clipboard_text,
            check_release,
            open_project,
            clear_versions
        ])
        .setup(move |app| {
            let host = app.state::<Arc<Host>>().inner().clone();
            *host.downloads.lock().unwrap() = app
                .path()
                .download_dir()
                .unwrap_or(root.clone())
                .join("JMComic")
                .to_string_lossy()
                .into_owned();
            host.dirs
                .lock()
                .unwrap()
                .insert(host.downloads.lock().unwrap().clone());
            host.mark("window_start");
            let bg = host.clone();
            std::thread::spawn(move || {
                let _ = bg.worker();
            });
            let (width, height) = app
                .primary_monitor()?
                .map(|m| {
                    let size = m.size().to_logical::<f64>(m.scale_factor());
                    (
                        (size.width - 24.).clamp(820., 1200.),
                        (size.height - 80.).clamp(560., 800.),
                    )
                })
                .unwrap_or((1100., 720.));
            let win = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title(name)
                .inner_size(width, height)
                .min_inner_size(820., 560.)
                .data_directory(root.join("WebView2"))
                .decorations(false)
                .center()
                .build()?;
            host.mark("window");
            let _ = win;
            install(app.handle())?;
            let handle = app.handle().clone();
            std::thread::spawn(move || {
                while !host.stopping.load(Ordering::Acquire) {
                    let status = unsafe { WaitForSingleObject(wake.as_raw_handle(), 1000) };
                    match status {
                        WAIT_OBJECT_0 => show(&handle),
                        WAIT_TIMEOUT => continue,
                        _ => break,
                    }
                }
            });

            Ok(())
        })
        .build(tauri::generate_context!())?;
    app.run(move |_, event| {
        if let tauri::RunEvent::Exit = event {
            host.stop()
        }
    });
    drop(lock);
    Ok(())
}
fn main() {
    if let Err(e) = run() {
        if matches!(
            std::env::args().nth(1).as_deref(),
            Some("--benchmark" | "--self-test")
        ) {
            eprintln!("{e}");
            std::process::exit(1)
        }
        alert(&e.to_string(), MB_ICONERROR);
    }
}

#[cfg(test)]
mod tests {
    use super::ensure_webview;
    use std::cell::Cell;

    #[test]
    fn installed_and_diagnostic_modes_skip_setup() {
        assert!(ensure_webview(false, || true, || panic!()).is_ok());
        assert!(ensure_webview(true, || false, || panic!()).is_err());
    }

    #[test]
    fn missing_runtime_installs_and_rechecks() {
        let installed = Cell::new(false);
        ensure_webview(
            false,
            || installed.get(),
            || {
                installed.set(true);
                Ok(())
            },
        )
        .unwrap();
        assert!(installed.get());
    }

    #[test]
    fn missing_after_setup_is_an_error_even_with_zero_exit() {
        assert!(ensure_webview(false, || false, || Ok(())).is_err());
        let err = ensure_webview(false, || false, || Err(std::io::Error::other("offline")));
        assert!(err.unwrap_err().contains("offline"));
    }
}
