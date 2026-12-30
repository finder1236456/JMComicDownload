//! GNU WebView2 bindings normally import a sibling DLL. Resolve only the
//! pinned Microsoft loader, after publishing it to a private versioned path.
use std::{
    ffi::c_void,
    fs,
    io::{self, Write},
    os::windows::ffi::OsStrExt,
    path::Path,
    sync::OnceLock,
};
use windows_sys::Win32::System::LibraryLoader::{
    GetProcAddress, LoadLibraryExW, LOAD_LIBRARY_SEARCH_SYSTEM32,
};
static DLL: OnceLock<usize> = OnceLock::new();
static BYTES: &[u8] = include_bytes!(concat!(env!("OUT_DIR"), "/WebView2Loader.dll"));
pub fn init(root: &Path) -> io::Result<()> {
    let path = root.join("WebView2Loader-0.39.1.dll");
    if path.exists() {
        crate::runtime::plain(&path)?;
    }
    if fs::read(&path).as_deref().ok() != Some(BYTES) {
        // centre.lock serializes launches. Never load a partial or changed DLL.
        if path.exists() {
            fs::remove_file(&path)?;
        }
        fs::File::create_new(&path)?.write_all(BYTES)?;
        if fs::read(&path)? != BYTES {
            return Err(io::Error::other("WebView2 加载器校验失败"));
        }
    }
    let wide: Vec<u16> = path.as_os_str().encode_wide().chain([0]).collect();
    let h = unsafe {
        LoadLibraryExW(
            wide.as_ptr(),
            std::ptr::null_mut(),
            LOAD_LIBRARY_SEARCH_SYSTEM32,
        )
    };
    if h.is_null() {
        return Err(io::Error::last_os_error());
    }
    DLL.set(h as usize).unwrap();
    Ok(())
}
type Ptr = *mut c_void;
macro_rules! forward {
    ($name:ident, $($arg:ident),+) => {
        #[no_mangle]
        pub unsafe extern "system" fn $name($($arg:Ptr),+)->i32{
            let Some(module)=DLL.get() else{return -2147467259};
            let Some(proc)=GetProcAddress(*module as _,concat!(stringify!($name),"\0").as_ptr()) else{return -2147467259};
            let func:unsafe extern "system" fn($(forward!(@ty $arg)),+)->i32=std::mem::transmute(proc);
            func($($arg),+)
        }
    };
    (@ty $arg:ident)=>{Ptr};
}
forward!(
    GetAvailableCoreWebView2BrowserVersionString,
    folder,
    version
);
forward!(
    GetAvailableCoreWebView2BrowserVersionStringWithOptions,
    folder,
    options,
    version
);
forward!(
    CreateCoreWebView2EnvironmentWithOptions,
    folder,
    data,
    options,
    handler
);
forward!(CreateCoreWebView2Environment, handler);
forward!(CompareBrowserVersions, first, second, result);
