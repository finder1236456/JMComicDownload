use crate::runtime;
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    io::{self, BufRead, BufReader, Write},
    os::windows::{io::AsRawHandle, process::CommandExt},
    path::{Path, PathBuf},
    process::{Child, ChildStdin, Command, Stdio},
    sync::{
        atomic::{AtomicU64, Ordering},
        mpsc, Arc, Mutex,
    },
    thread,
    time::Duration,
};
use windows_sys::Win32::{Foundation::CloseHandle, System::JobObjects::*};

type Reply = Result<Value, String>;
type Pending = Arc<Mutex<HashMap<u64, mpsc::SyncSender<Reply>>>>;
struct Job(isize);
impl Drop for Job {
    fn drop(&mut self) {
        unsafe {
            CloseHandle(self.0 as _);
        }
    }
}
fn bind(child: &Child) -> io::Result<Job> {
    unsafe {
        let raw = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if raw.is_null() {
            return Err(io::Error::last_os_error());
        }
        let job = Job(raw as isize);
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            raw,
            JobObjectExtendedLimitInformation,
            (&info as *const _ as *const u8).cast(),
            std::mem::size_of_val(&info) as u32,
        ) == 0
            || AssignProcessToJobObject(raw, child.as_raw_handle()) == 0
        {
            return Err(io::Error::last_os_error());
        }
        Ok(job)
    }
}

pub struct Worker {
    root: PathBuf,
    media: Mutex<bool>,
    proc: Mutex<Child>,
    stdin: Mutex<ChildStdin>,
    pending: Pending,
    next: AtomicU64,
    _job: Job,
}
impl Worker {
    pub fn start(root: &Path, channel: crate::Watch, host: &crate::Host) -> io::Result<Self> {
        let dir = runtime::prepare(root, false)?;
        host.mark("cached");
        let mut child = Command::new(dir.join("python.exe"))
            .current_dir(&dir)
            .args(["-I", "-S", "-B", "-m", "jmcomicdownload.worker"])
            .arg(root)
            .creation_flags(0x08000000)
            .env_remove("PYTHONHOME")
            .env_remove("PYTHONPATH")
            .env(
                "PATH",
                format!(
                    r"{}\System32",
                    std::env::var("SystemRoot").unwrap_or("C:\\Windows".into())
                ),
            )
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()?;
        let job = match bind(&child) {
            Ok(job) => job,
            Err(e) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(e);
            }
        };
        let stdin = child.stdin.take().unwrap();
        let out = child.stdout.take().unwrap();
        let pending: Pending = Default::default();
        let replies = pending.clone();
        thread::spawn(move || {
            let mut reader = BufReader::new(out);
            let mut buf = Vec::new();
            loop {
                buf.clear();
                if !matches!(
                    std::io::Read::take(&mut reader, 1048577).read_until(b'\n', &mut buf),
                    Ok(1..=1048576)
                ) {
                    break;
                }
                let Ok(mut msg) = serde_json::from_slice::<Value>(&buf) else {
                    break;
                };
                if msg["event"] == "changed" {
                    if let Some(ch) = channel.lock().unwrap().as_ref() {
                        let _ = ch.send(msg["revision"].clone());
                    }
                    continue;
                }
                let Some(id) = msg["id"].as_u64() else { break };
                if let Some(send) = replies.lock().unwrap().remove(&id) {
                    let _ = send.send(if let Some(e) = msg["error"].as_str() {
                        Err(e.to_string())
                    } else {
                        Ok(msg["data"].take())
                    });
                }
            }
            if let Some(ch) = channel.lock().unwrap().as_ref() {
                let _ = ch.send(json!(-1));
            }
            for (_, tx) in replies.lock().unwrap().drain() {
                let _ = tx.send(Err("后台已断开，请重新连接".into()));
            }
        });
        Ok(Self {
            root: root.to_owned(),
            media: Mutex::new(false),
            proc: Mutex::new(child),
            stdin: Mutex::new(stdin),
            pending,
            next: AtomicU64::new(1),
            _job: job,
        })
    }
    pub fn call(&self, method: &str, params: Value) -> Reply {
        if method == "cover.get" {
            let hit = self.call("cover.cached", params.clone())?;
            if hit != false {
                return Ok(hit);
            }
        }
        if method == "tasks.add"
            || (method == "tasks.action" && params["op"] != "pause")
            || method == "cover.get"
            || method.starts_with("discover.")
            || method == "selftest"
            || (method == "deletion.confirm" && params["deleteFiles"] == true)
        {
            let mut loaded = self.media.lock().unwrap();
            if !*loaded {
                let dir = runtime::prepare(&self.root, true).map_err(|e| e.to_string())?;
                self.call("media.init", json!({"path": dir.join("Lib")}))?;
                *loaded = true;
            }
        }
        let id = self.next.fetch_add(1, Ordering::Relaxed);
        let (tx, rx) = mpsc::sync_channel(1);
        let line = json!({"v":1,"id":id,"method":method,"params":params}).to_string() + "\n";
        if line.len() > 1048576 {
            return Err("请求过大".into());
        }
        self.pending.lock().unwrap().insert(id, tx);
        if self
            .stdin
            .lock()
            .unwrap()
            .write_all(line.as_bytes())
            .is_err()
        {
            self.pending.lock().unwrap().remove(&id);
            return Err("后台连接已关闭".into());
        }
        let timeout = if method == "shutdown" {
            2
        } else if matches!(method, "hello" | "deletion.preview" | "deletion.confirm") {
            180
        } else {
            30
        };
        rx.recv_timeout(Duration::from_secs(timeout))
            .unwrap_or_else(|_| {
                self.pending.lock().unwrap().remove(&id);
                Err("操作等待超时，请刷新后检查结果".into())
            })
    }
    pub fn stop(&self) {
        let _ = self.call("shutdown", Value::Null);
        let mut p = self.proc.lock().unwrap();
        for _ in 0..50 {
            if matches!(p.try_wait(), Ok(Some(_))) {
                return;
            }
            thread::sleep(Duration::from_millis(50));
        }
        let _ = p.kill();
        let _ = p.wait();
    }
}
