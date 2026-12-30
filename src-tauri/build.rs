fn main() {
    if std::env::var("CARGO_CFG_TARGET_ENV").unwrap() == "gnu" {
        let cargo = std::env::var_os("CARGO_HOME")
            .map(std::path::PathBuf::from)
            .unwrap_or_else(|| {
                std::path::PathBuf::from(std::env::var_os("USERPROFILE").unwrap()).join(".cargo")
            });
        let dll = std::fs::read_dir(cargo.join("registry/src"))
            .unwrap()
            .flatten()
            .map(|d| {
                d.path()
                    .join("webview2-com-sys-0.39.1/x64/WebView2Loader.dll")
            })
            .find(|p| p.is_file())
            .expect("WebView2Loader.dll in pinned Cargo dependency");
        std::fs::copy(
            dll,
            std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap())
                .join("WebView2Loader.dll"),
        )
        .unwrap();
    }
    tauri_build::build();
    println!("cargo:rerun-if-changed=../build/payload.json");
}
