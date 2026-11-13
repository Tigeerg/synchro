fn main() {
    #[cfg(windows)]
    embed_icon();
    slint_build::compile("ui/appwindow.slint").expect("failed to compile Slint UI");
}

/// Compile `app.rc` with the Windows SDK `rc.exe` and pass the resulting
/// `.res` to the linker so `synchro-desktop.exe` carries the brand icon
/// (Explorer, taskbar and shortcuts picked up from the exe). Best-effort: a
/// missing SDK only prints a warning and leaves the exe iconless.
#[cfg(windows)]
fn embed_icon() {
    use std::path::PathBuf;
    use std::process::Command;

    println!("cargo:rerun-if-changed=app.rc");
    println!("cargo:rerun-if-changed=assets/synchro-node.ico");

    let manifest = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").expect("manifest dir"));
    let out = PathBuf::from(std::env::var("OUT_DIR").expect("out dir"));
    let Some(rc) = find_rc() else {
        println!("cargo:warning=rc.exe not found; exe icon not embedded");
        return;
    };
    let res = out.join("synchro-node.res");
    let status = Command::new(&rc)
        .arg("/nologo")
        .arg("/fo")
        .arg(&res)
        .arg(manifest.join("app.rc"))
        .current_dir(&manifest)
        .status();
    match status {
        Ok(s) if s.success() && res.is_file() => {
            println!("cargo:rustc-link-arg={}", res.display());
        }
        _ => println!("cargo:warning=failed to compile app.rc; exe icon not embedded"),
    }
}

/// Find the newest Windows SDK x64 `rc.exe` under `Windows Kits\10\bin`.
#[cfg(windows)]
fn find_rc() -> Option<std::path::PathBuf> {
    let base = std::path::Path::new("C:\\Program Files (x86)\\Windows Kits\\10\\bin");
    let mut best: Option<(u64, std::path::PathBuf)> = None;
    for entry in std::fs::read_dir(base).ok()?.flatten() {
        let version = entry.file_name().to_string_lossy().into_owned();
        let rc = entry.path().join("x64").join("rc.exe");
        if !rc.is_file() {
            continue;
        }
        let key = version
            .split('.')
            .filter_map(|p| p.parse::<u64>().ok())
            .fold(0u64, |acc, n| acc.saturating_mul(1000).saturating_add(n));
        if best.as_ref().map(|(k, _)| key > *k).unwrap_or(true) {
            best = Some((key, rc));
        }
    }
    best.map(|(_, path)| path)
}
