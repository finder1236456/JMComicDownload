use crate::{alert, runtime, Host};
use serde_json::{json, Value};
use std::{
    fs,
    path::{Path, PathBuf},
    process::Command,
    sync::{atomic::Ordering, Arc},
    time::Duration,
};
use tauri::{
    menu::{Menu, MenuItem},
    tray::{TrayIconBuilder, TrayIconEvent},
    Manager, State,
};
use windows_sys::Win32::UI::WindowsAndMessaging::*;

pub fn show(app: &tauri::AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.show();
        let _ = w.unminimize();
        let _ = w.set_focus();
    }
}
pub fn install(app: &tauri::AppHandle) -> tauri::Result<()> {
    let open = MenuItem::with_id(app, "show", "显示窗口", true, None::<&str>)?;
    let exit = MenuItem::with_id(app, "exit", "退出", true, None::<&str>)?;
    let menu = Menu::with_items(app, &[&open, &exit])?;
    let tray = TrayIconBuilder::with_id("center")
        .tooltip("JMComicDownload")
        .icon(app.default_window_icon().unwrap().clone())
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, e| match e.id().as_ref() {
            "show" => show(app),
            "exit" => app.exit(0),
            _ => {}
        })
        .on_tray_icon_event(|tray, e| {
            if matches!(e, TrayIconEvent::DoubleClick { .. }) {
                show(tray.app_handle())
            }
        })
        .build(app)?;
    tray.set_visible(false)?;
    let window = app.get_webview_window("main").unwrap();
    let handle = app.clone();
    window.on_window_event(move |event| {
        if let tauri::WindowEvent::CloseRequested { api, .. } = event {
            let h = handle.state::<Arc<Host>>();
            if !h.bench && h.tray.load(Ordering::Acquire) {
                api.prevent_close();
                if let Some(w) = handle.get_webview_window("main") {
                    let _ = w.hide();
                }
            }
        }
    });
    Ok(())
}

#[tauri::command]
pub async fn choose_directory(host: State<'_, Arc<Host>>) -> Result<Option<String>, String> {
    if let Some(f) = rfd::AsyncFileDialog::new()
        .set_title("选择保存目录")
        .pick_folder()
        .await
    {
        let path = f.path().to_string_lossy().into_owned();
        host.dirs.lock().unwrap().insert(path.clone());
        return Ok(Some(path));
    }
    Ok(None)
}
pub fn authorize(host: &Host, value: &Value) -> Result<(), String> {
    let p = value["path"].as_str().ok_or("保存路径无效")?;
    let path = Path::new(p);
    if !path.is_absolute()
        || p.len() > 4000
        || p.contains('\0')
        || p.starts_with(r"\\.\")
        || p.starts_with(r"\\?\")
    {
        return Err("请输入完整的保存路径".into());
    }
    if !host.dirs.lock().unwrap().contains(p) {
        if alert(
            &format!("允许将下载任务保存在以下目录？\n{p}"),
            MB_YESNO | MB_ICONQUESTION,
        ) != IDYES
        {
            return Err("已取消授权".into());
        }
        host.dirs.lock().unwrap().insert(p.to_string());
    }
    Ok(())
}

#[tauri::command]
pub fn clipboard_text() -> Result<String, String> {
    let text = arboard::Clipboard::new()
        .and_then(|mut c| c.get_text())
        .map_err(|_| "请使用 Ctrl+V 粘贴".to_string())?;
    if text.len() > 100000 {
        return Err("剪贴板内容过长".into());
    }
    Ok(text)
}

#[tauri::command]
pub async fn folder_open(host: State<'_, Arc<Host>>, key: String) -> Result<(), String> {
    let h = host.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let v = h.worker()?.call("folder.get", json!({"key":key}))?;
        let dir = PathBuf::from(v.as_str().ok_or("找不到任务目录")?);
        if !dir.is_absolute() || !dir.is_dir() {
            return Err("任务目录不存在".to_string());
        }
        let exe = PathBuf::from(std::env::var_os("SystemRoot").ok_or("找不到资源管理器")?)
            .join("explorer.exe");
        Command::new(exe)
            .arg(dir)
            .spawn()
            .map_err(|e| e.to_string())?;
        Ok(())
    })
    .await
    .map_err(|e| e.to_string())?
}
#[tauri::command]
pub async fn check_release() -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(||{
        use ureq::tls::{TlsProvider,TlsConfig,RootCerts};
        let agent=ureq::Agent::config_builder().timeout_global(Some(Duration::from_secs(12)))
           .tls_config(TlsConfig::builder().provider(TlsProvider::NativeTls).root_certs(RootCerts::PlatformVerifier).build())
           .build().new_agent();
        let body=agent.get("https://api.github.com/repos/finder1236456/JMComicDownload/releases/latest")
          .header("User-Agent",concat!("JMComicDownload/", env!("CARGO_PKG_VERSION"))).call().map_err(|e|e.to_string())?
          .body_mut().with_config().limit(1048576).read_to_vec().map_err(|e|e.to_string())?;
        let value:Value=serde_json::from_slice(&body).map_err(|e|e.to_string())?;
        let latest=semver::Version::parse(value["tag_name"].as_str().ok_or("无可用版本")?.trim_start_matches('v')).map_err(|e|e.to_string())?;
        Ok(json!({"latest":latest.to_string(),"newer":latest>semver::Version::parse(env!("CARGO_PKG_VERSION")).unwrap()}))
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
pub fn open_project(project: String) -> Result<(), String> {
    let url = match project.as_str() {
        "origin" => "https://github.com/finder1236456/JMComicDownload",
        "release" => "https://github.com/finder1236456/JMComicDownload/releases",
        "upstream" => "https://github.com/hect0x7/JMComic-Crawler-Python",
        _ => return Err("不支持的链接".into()),
    };
    Command::new(
        PathBuf::from(std::env::var_os("SystemRoot").ok_or("无法打开浏览器")?).join("explorer.exe"),
    )
    .arg(url)
    .spawn()
    .map_err(|e| e.to_string())?;
    Ok(())
}
#[tauri::command]
pub async fn clear_versions(host: State<'_, Arc<Host>>) -> Result<usize, String> {
    let root = host.root.clone();
    tauri::async_runtime::spawn_blocking(move || -> Result<usize, String> {
        let current = runtime::current(&root);
        let versions = root.join("runtime/win-x64");
        for base in [root.join("runtime"), versions.clone()] {
            runtime::plain(&base).map_err(|e| e.to_string())?;
        }
        let mut n = 0;
        for v in fs::read_dir(versions).map_err(|e| e.to_string())?.flatten() {
            let version = v.path();
            if runtime::plain(&version).is_err()
                || version == current.parent().unwrap()
                || semver::Version::parse(&v.file_name().to_string_lossy()).is_err()
            {
                continue;
            }
            for item in fs::read_dir(version).map_err(|e| e.to_string())?.flatten() {
                let path = item.path();
                if runtime::remove_old_group(&path).map_err(|e| e.to_string())? {
                    n += 1;
                }
            }
        }
        Ok(n)
    })
    .await
    .map_err(|e| e.to_string())?
}
