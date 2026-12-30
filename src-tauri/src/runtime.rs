use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::sync::LazyLock;
use std::{
    collections::BTreeMap,
    env,
    fs::{self, File},
    io::{self, Cursor, Read, Seek, SeekFrom, Write},
    os::windows::fs::MetadataExt,
    path::{Path, PathBuf},
};

#[derive(Deserialize)]
struct Manifest {
    files: BTreeMap<String, (u64, String)>,
    digest: String,
    size: u64,
}
static MANIFEST: LazyLock<Manifest> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../build/payload.json")).unwrap());
const SETUP_HASH: &str = "63e5bf691a7ef836950a28ab98dca63a0572bdadabe15a69588e61cf7f1812a1";

pub fn current(root: &Path) -> PathBuf {
    root.join("runtime/win-x64")
        .join(env!("CARGO_PKG_VERSION"))
        .join(&MANIFEST.digest)
}
pub fn plain(p: &Path) -> io::Result<()> {
    if fs::symlink_metadata(p)?.file_attributes() & 0x400 != 0 {
        return Err(io::Error::other("不支持重解析点"));
    }
    Ok(())
}
pub fn mkdir(p: &Path) -> io::Result<()> {
    if !p.exists() {
        fs::create_dir(p)?
    }
    plain(p)
}
fn overlay() -> io::Result<(File, u64)> {
    let mut exe = File::open(env::current_exe()?)?;
    exe.seek(SeekFrom::End(-16))?;
    let mut buf = [0; 16];
    exe.read_exact(&mut buf)?;
    if &buf[8..] != b"JMCDV200" {
        return Err(io::Error::other("请运行打包后的完整 EXE"));
    }
    let offset = u64::from_le_bytes(buf[..8].try_into().unwrap());
    exe.seek(SeekFrom::Start(offset))?;
    Ok((exe, offset))
}
fn inspect(dir: &Path, base: &Path, keys: &mut Vec<String>) -> io::Result<()> {
    plain(dir)?;
    for item in fs::read_dir(dir)? {
        let p = item?.path();
        plain(&p)?;
        if p.is_dir() {
            inspect(&p, base, keys)?;
            continue;
        }
        let key = p
            .strip_prefix(base)
            .unwrap()
            .to_string_lossy()
            .replace('\\', "/");
        if !MANIFEST.files.contains_key(&key) {
            return Err(io::Error::other("缓存中出现未知文件"));
        }
        keys.push(key);
    }
    Ok(())
}
fn parallel<T: Sync>(keys: &[T], f: impl Fn(&T) -> io::Result<()> + Sync) -> io::Result<()> {
    std::thread::scope(|s| {
        let threads: Vec<_> = (0..4)
            .map(|i| {
                s.spawn({
                    let f = &f;
                    move || keys.iter().skip(i).step_by(4).try_for_each(f)
                })
            })
            .collect();
        for thread in threads {
            thread
                .join()
                .map_err(|_| io::Error::other("运行库处理失败"))??
        }
        Ok(())
    })
}
fn check(dir: &Path) -> io::Result<Vec<String>> {
    let mut files = vec![];
    inspect(dir, dir, &mut files)?;
    parallel(&files, |key| {
        let p = dir.join(key);
        let (size, hash) = &MANIFEST.files[key];
        if p.metadata()?.len() != *size || format!("{:x}", Sha256::digest(fs::read(&p)?)) != *hash {
            return Err(io::Error::other("运行库校验失败"));
        }
        Ok(())
    })?;
    Ok(files)
}
fn extract(dir: &Path, keys: Vec<&String>) -> io::Result<()> {
    if keys.is_empty() {
        return Ok(());
    }
    let (mut exe, _) = overlay()?;
    let mut data = vec![0; MANIFEST.size as usize];
    exe.read_exact(&mut data)?;
    if format!("{:x}", Sha256::digest(&data)) != MANIFEST.digest {
        return Err(io::Error::other("内嵌运行库损坏，请重新下载"));
    }
    let zip = zip::ZipArchive::new(Cursor::new(data.as_slice()))?;
    parallel(&keys, |key| {
        let (size, hash) = &MANIFEST.files[*key];
        let mut archive = zip.clone();
        let entry = archive.by_name(key)?;
        let dest = dir.join(
            entry
                .enclosed_name()
                .ok_or_else(|| io::Error::other("非法路径"))?,
        );
        fs::create_dir_all(dest.parent().unwrap())?;
        let mut bytes = Vec::with_capacity(*size as usize);
        entry.take(*size + 1).read_to_end(&mut bytes)?;
        if bytes.len() as u64 != *size || format!("{:x}", Sha256::digest(&bytes)) != *hash {
            return Err(io::Error::other("运行库内容损坏"));
        }
        File::create_new(dest)?.write_all(&bytes)
    })
}
// Never put the media directory on Python's search path until its entire tree
// has passed verification. Invalid generations are never repaired in place.
pub fn prepare(root: &Path, media: bool) -> io::Result<PathBuf> {
    let dir = current(root);
    for p in [
        root.join("runtime"),
        root.join("runtime/win-x64"),
        dir.parent().unwrap().to_owned(),
    ] {
        mkdir(&p)?
    }
    let group = if media { "media" } else { "core" };
    let required: Vec<_> = MANIFEST
        .files
        .keys()
        .filter(|key| key.contains('/') == media)
        .collect();
    for n in 0..1024 {
        let stage = dir.with_extension(format!("{group}-{n}"));
        if stage.exists() {
            if let Ok(keys) = check(&stage) {
                if keys.len() == required.len() && keys.iter().all(|key| key.contains('/') == media)
                {
                    return Ok(stage);
                }
            }
            continue;
        }
        fs::create_dir(&stage)?;
        extract(&stage, required)?;
        return Ok(stage);
    }
    Err(io::Error::other("运行库修复次数过多"))
}
// Only remove recognized files. A directory with foreign entries or links
// is skipped in full. Never recursively delete a user-supplied tree.
pub fn remove_old_group(dir: &Path) -> io::Result<bool> {
    let Some(name) = dir.file_name().and_then(|s| s.to_str()) else {
        return Ok(false);
    };
    let Some((hash, group)) = name.split_once('.') else {
        return Ok(false);
    };
    let Some((kind, n)) = group.split_once('-') else {
        return Ok(false);
    };
    if hash.len() != 64
        || !hash.chars().all(|c| c.is_ascii_hexdigit())
        || n.parse::<u16>().is_err()
        || !matches!(kind, "core" | "media")
    {
        return Ok(false);
    }
    let mut keys = Vec::new();
    if inspect(dir, dir, &mut keys).is_err()
        || keys.iter().any(|s| s.contains('/') != (kind == "media"))
    {
        return Ok(false);
    }
    let anchor = if kind == "core" {
        "app.zip"
    } else {
        "Lib/jmcomic/__init__.py"
    };
    if !keys.iter().any(|k| k == anchor) {
        return Ok(false);
    }
    let mut dirs = std::collections::BTreeSet::new();
    for key in keys {
        let path = dir.join(key);
        fs::remove_file(&path)?;
        dirs.extend(
            path.ancestors()
                .skip(1)
                .take_while(|p| *p != dir)
                .map(Path::to_path_buf),
        );
    }
    for child in dirs.iter().rev() {
        let _ = fs::remove_dir(child);
    }
    let _ = fs::remove_dir(dir);
    Ok(true)
}

pub fn install_webview(root: &Path) -> io::Result<()> {
    use std::os::windows::{fs::OpenOptionsExt, process::CommandExt};
    use std::process::Command;
    use windows_sys::Win32::Storage::FileSystem::FILE_SHARE_READ;

    let (mut exe, start) = overlay()?;
    const SIZE: u64 = 1_997_576;
    if start.checked_add(MANIFEST.size + SIZE + 16) != Some(exe.metadata()?.len()) {
        return Err(io::Error::other(
            "WebView2 联网安装程序大小不符，请重新下载应用",
        ));
    }
    exe.seek(SeekFrom::Start(start + MANIFEST.size))?;
    let mut bytes = vec![0; SIZE as usize];
    exe.read_exact(&mut bytes)?;
    if format!("{:x}", Sha256::digest(&bytes)) != SETUP_HASH {
        return Err(io::Error::other(
            "WebView2 联网安装程序校验失败，请重新下载应用",
        ));
    }
    let path = root.join(format!("WebView2Setup-{}.exe", std::process::id()));
    let out = File::create_new(&path)?;
    let result = (|| {
        let mut out = out;
        out.write_all(&bytes)?;
        drop(out);
        // Keep a read-only handle through process creation to prevent replacement.
        let mut pinned = File::options()
            .read(true)
            .share_mode(FILE_SHARE_READ)
            .open(&path)?;
        plain(&path)?;
        if pinned.metadata()?.len() != SIZE {
            return Err(io::Error::other("WebView2 安装程序大小异常"));
        }
        pinned.read_exact(&mut bytes)?;
        if format!("{:x}", Sha256::digest(&bytes)) != SETUP_HASH {
            return Err(io::Error::other("WebView2 安装程序写入后校验失败"));
        }
        let status = Command::new(&path)
            .current_dir(root)
            .args(["/silent", "/install"])
            .creation_flags(0x08000000)
            .status()?;
        if !status.success() {
            return Err(io::Error::other(format!("微软安装程序返回 {status}")));
        }
        Ok(())
    })();
    let _ = fs::remove_file(&path);
    result
}
