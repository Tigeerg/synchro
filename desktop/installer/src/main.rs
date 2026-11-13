//! Single self-extracting installer for the Synchro desktop client (Windows).
//!
//! A non-technical user double-clicks `Synchro-Setup.exe`; this program:
//!
//! 1. resolves `%LOCALAPPDATA%\Synchro` (the shared `state_dir`),
//! 2. writes `synchro-desktop.exe`, `synchro-agent.exe` and `synchro-mcp.exe`
//!    there, only when a file is missing or its bytes changed (from a bundled
//!    payload when built by the packaging script, or from sibling files for a
//!    plain dev copy) — so a re-run is fast and does not stop a running app
//!    just to rewrite identical binaries,
//! 3. seeds a default `agent-config.json` if none exists yet (never clobbers an
//!    already-logged-in config),
//! 4. (re)creates a Desktop **and** a Start Menu shortcut to
//!    `synchro-desktop.exe` in `%LOCALAPPDATA%\Synchro`,
//! 5. launches `synchro-desktop.exe`.
//!
//! Every subprocess (`taskkill`, `wscript`) is spawned with `CREATE_NO_WINDOW`
//! so no console window flashes. Shortcuts always point at the installed
//! `synchro-desktop.exe`, never at this installer.
//!
//! Failures are shown in a friendly message box instead of a crash (no console
//! window, since the crate is `windows_subsystem`).

#![cfg_attr(windows, windows_subsystem = "windows")]

use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::Duration;

/// Brand icon (multi-size `.ico`), embedded so the Desktop / Start Menu
/// shortcuts show a real app icon even though the exe carries no resource.
const APP_ICON: &[u8] = include_bytes!("../../ui/assets/synchro-node.ico");

/// The payload files, as `<source-name> -> <state_dir file name>`. Only used by
/// the non-bundled build (`copy_payload_from_siblings`); a bundled install
/// embeds `BUNDLED` instead.
#[cfg(not(synchro_bundle))]
const PAYLOAD: &[(&str, &str)] = &[
    ("synchro-desktop.exe", "synchro-desktop.exe"),
    ("synchro-agent.exe", "synchro-agent.exe"),
    ("synchro-mcp.exe", "synchro-mcp.exe"),
];

// When `cargo build` ran with `SYNCHRO_BUNDLE_DIR` set (see build.rs), embed the
// release binaries so the installer is a single self-contained `.exe`.
#[cfg(synchro_bundle)]
const BUNDLED: &[(&'static [u8], &'static str)] = &[
    (
        include_bytes!(concat!(env!("SYNCHRO_BUNDLE_DIR"), "/synchro-desktop.exe")),
        "synchro-desktop.exe",
    ),
    (
        include_bytes!(concat!(env!("SYNCHRO_BUNDLE_DIR"), "/synchro-agent.exe")),
        "synchro-agent.exe",
    ),
    (
        include_bytes!(concat!(env!("SYNCHRO_BUNDLE_DIR"), "/synchro-mcp.exe")),
        "synchro-mcp.exe",
    ),
];

fn main() {
    if let Err(message) = run() {
        report_failure(&message);
        std::process::exit(1);
    }
}

fn run() -> Result<(), String> {
    let state = state_dir();
    std::fs::create_dir_all(&state)
        .map_err(|e| format!("не удалось создать папку приложения: {e}"))?;

    let payload = payload()?;

    // Only touch the files that are actually missing or have changed bytes.
    // Skipping identical binaries keeps an idempotent re-run fast and, more
    // importantly, means we never stop a running Synchro (killing the app) just
    // to rewrite byte-for-byte the same executables back.
    let to_rewrite: Vec<(Vec<u8>, String)> = payload
        .into_iter()
        .filter(|(bytes, name)| needs_rewrite(&state, name, bytes))
        .collect();

    if !to_rewrite.is_empty() {
        // A running Synchro app keeps its own exe locked (ERROR_SHARING_VIOLATION),
        // so a re-install/upgrade must stop it before overwriting the binaries.
        #[cfg(windows)]
        stop_running_processes();

        for (bytes, name) in &to_rewrite {
            write_with_retry(&state, name, bytes)?;
        }
    }

    seed_default_config(&state);

    // Drop the brand icon next to the app so shortcuts can point at it.
    let icon_path = state.join("synchro-node.ico");
    if std::fs::read(&icon_path)
        .map(|b| b.as_slice() != APP_ICON)
        .unwrap_or(true)
    {
        let _ = std::fs::write(&icon_path, APP_ICON);
    }

    #[cfg(windows)]
    create_shortcuts(&state)?;

    launch_desktop(&state);

    // A real install/upgrade (at least one file was actually written) confirms
    // to the user with a message box. Idempotent re-runs that had nothing to
    // write skip the box, so relaunching feels instant. The success box stays
    // silent under `SYNCHRO_INSTALLER_NO_PROMPT` (automated install tests).
    #[cfg(windows)]
    if !to_rewrite.is_empty() && std::env::var_os("SYNCHRO_INSTALLER_NO_PROMPT").is_none() {
        show_message_box(
            "Готово. Установка завершена, Synchro Node запускается.",
            "Synchro Node — установка",
            MB_ICONINFORMATION,
        );
    }
    Ok(())
}

/// True when the destination either does not exist or its bytes differ from the
/// payload, i.e. the file genuinely needs (re)writing.
fn needs_rewrite(state: &Path, name: &str, bytes: &[u8]) -> bool {
    match std::fs::read(state.join(name)) {
        Ok(existing) => existing.as_slice() != bytes,
        Err(_) => true,
    }
}

/// Best-effort stop of any running Synchro components so their exe files are
/// not locked during overwrite. `taskkill /F /IM` never touches this installer
/// itself (we only target the three app names), and "process not found" is
/// ignored — a clean install should work whether or not the app is running.
///
/// Each `taskkill` is spawned with `CREATE_NO_WINDOW` (0x0800_0000) so that no
/// console window flashes next to the GUI installer.
#[cfg(windows)]
fn stop_running_processes() {
    use std::os::windows::process::CommandExt;
    for name in [
        "synchro-desktop.exe",
        "synchro-agent.exe",
        "synchro-mcp.exe",
    ] {
        let _ = Command::new("taskkill")
            .args(["/F", "/IM", name])
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
            .output();
    }
    // Give the OS a moment to release the file handles before we copy.
    std::thread::sleep(Duration::from_millis(300));
}

/// Write one payload file, retrying a few times with a short backoff to absorb
/// the small delay between `taskkill` returning and the OS unlocking the file.
fn write_with_retry(state: &Path, name: &str, bytes: &[u8]) -> Result<(), String> {
    let dest = state.join(name);
    let mut last_err = None;
    for attempt in 0..5u32 {
        match std::fs::write(&dest, bytes) {
            Ok(()) => return Ok(()),
            Err(e) => {
                last_err = Some(e);
                std::thread::sleep(Duration::from_millis(150 * (attempt as u64 + 1)));
            }
        }
    }
    Err(format!(
        "не удалось записать {}: {}",
        dest.display(),
        last_err.map(|e| e.to_string()).unwrap_or_default()
    ))
}

/// Return the payload as `(bytes, filename)`, from embedded bytes or, in a
/// dev/plain build, the same-named siblings next to this executable.
fn payload() -> Result<Vec<(Vec<u8>, String)>, String> {
    #[cfg(synchro_bundle)]
    {
        Ok(BUNDLED
            .iter()
            .map(|(bytes, name)| (bytes.to_vec(), name.to_string()))
            .collect())
    }
    #[cfg(not(synchro_bundle))]
    {
        copy_payload_from_siblings()
    }
}

/// Read the three `.exe`s from the directory this installer lives in (used when
/// the payload is not embedded, e.g. running straight out of `target/release`).
#[cfg(not(synchro_bundle))]
fn copy_payload_from_siblings() -> Result<Vec<(Vec<u8>, String)>, String> {
    let dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .ok_or_else(|| "не удалось определить папку установщика".to_string())?;
    let mut out = Vec::new();
    for (filename, target) in PAYLOAD {
        let path = dir.join(filename);
        let bytes = std::fs::read(&path)
            .map_err(|_| format!("не найден компонент {filename} рядом с установщиком"))?;
        out.push((bytes, target.to_string()));
    }
    Ok(out)
}

/// Untouched config. Wait-a-moment behavior: the desktop client overwrites this
/// on login. We only seed it when the file is absent so a logged-in user's
/// server/device settings are never wiped by reinstalling.
fn seed_default_config(state: &Path) {
    let path = state.join("agent-config.json");
    if path.exists() {
        return;
    }
    let default = serde_json::json!({
        "server_ws": "",
        "device_key": "",
        "device_id": "",
        "name": "",
        "capabilities": ["code.compile"],
    });
    if let Ok(bytes) = serde_json::to_vec_pretty(&default) {
        let _ = std::fs::write(&path, bytes);
    }
}

/// Where the desktop client and this installer both put state: on Windows
/// `%LOCALAPPDATA%\Synchro`. Mirrors `synchro-ipc::state_dir`.
fn state_dir() -> PathBuf {
    if let Some(dir) = std::env::var_os("LOCALAPPDATA") {
        return PathBuf::from(dir).join("Synchro");
    }
    std::env::temp_dir().join("synchro")
}

/// Create a Desktop shortcut **and** a Start Menu shortcut, both pointing at
/// the installed `synchro-desktop.exe` (never at this installer). Built via a
/// single temporary VBScript run by `wscript` (no admin, no PowerShell quoting
/// pitfalls); `%APPDATA%\...\Start Menu\Programs` always exists, so the Start
/// Menu entry needs no folder creation.
#[cfg(windows)]
fn create_shortcuts(state: &Path) -> Result<(), String> {
    use std::os::windows::process::CommandExt;

    let desktop_exe = state
        .join("synchro-desktop.exe")
        .to_string_lossy()
        .into_owned();
    let work_dir = vbs_quote(&state.to_string_lossy());
    let target = vbs_quote(&desktop_exe);
    let icon = vbs_quote(&state.join("synchro-node.ico").to_string_lossy());

    let vbs = format!(
        "Set shell = CreateObject(\"WScript.Shell\")\n\
         Set sc = shell.CreateShortcut(shell.SpecialFolders(\"Desktop\") & \"\\Synchro Node.lnk\")\n\
         sc.TargetPath = \"{target}\"\n\
         sc.WorkingDirectory = \"{work_dir}\"\n\
         sc.Description = \"Synchro Node\"\n\
         sc.IconLocation = \"{icon},0\"\n\
         sc.Save\n\
         Set sc = Nothing\n\
         Set sc = shell.CreateShortcut(shell.SpecialFolders(\"StartMenu\") & \"\\Programs\\Synchro Node.lnk\")\n\
         sc.TargetPath = \"{target}\"\n\
         sc.WorkingDirectory = \"{work_dir}\"\n\
         sc.Description = \"Synchro Node\"\n\
         sc.IconLocation = \"{icon},0\"\n\
         sc.Save\n"
    );
    let script = std::env::temp_dir().join("synchro-installer-shortcut.vbs");
    std::fs::write(&script, vbs).map_err(|e| format!("не удалось создать ярлык: {e}"))?;
    let status = Command::new("wscript.exe")
        .args(["/nologo", "/b"])
        .arg(&script)
        .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
        .status()
        .map_err(|e| format!("не удалось создать ярлык: {e}"))?;
    if !status.success() {
        return Err("не удалось создать ярлыки".to_string());
    }
    Ok(())
}

/// Escape a path for embedding into a double-quoted VBScript string literal.
#[cfg(windows)]
fn vbs_quote(value: &str) -> String {
    value.replace('"', "\"\"")
}

/// Start the desktop client so install looks "done" to the user.
fn launch_desktop(state: &Path) {
    let _ = Command::new(state.join("synchro-desktop.exe"))
        .current_dir(state)
        .spawn();
}

// Show a friendly message box (no console) via the Win32 `MessageBoxW` API.
//
// We go through `MessageBoxW` with UTF-16 strings (converted from the UTF-8
// Rust string literals in this file) instead of shelling out to PowerShell,
// which on PS 5.1 read text files as the system ANSI codepage (CP1251) and so
// garbled Cyrillic. Wide-16 is the only reliably Unicode-correct path for a
// Russian audience.
#[cfg(windows)]
#[link(name = "user32")]
extern "system" {
    fn MessageBoxW(
        hwnd: *mut core::ffi::c_void,
        lp_text: *const u16,
        lp_caption: *const u16,
        u_type: u32,
    ) -> i32;
}

/// `MB_OK` (default) combined with an icon for a light/informational dialog.
#[cfg(windows)]
const MB_ICONINFORMATION: u32 = 0x0000_0040;
/// `MB_OK` combined with a stop/error icon for a failure dialog.
#[cfg(windows)]
const MB_ICONERROR: u32 = 0x0000_0010;

/// Block on a Win32 message box with UTF-16 title and body.
#[cfg(windows)]
fn show_message_box(text: &str, caption: &str, icon: u32) {
    let text_u: Vec<u16> = text.encode_utf16().chain(Some(0)).collect();
    let caption_u: Vec<u16> = caption.encode_utf16().chain(Some(0)).collect();
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            text_u.as_ptr(),
            caption_u.as_ptr(),
            icon,
        );
    }
}

/// Show a friendly error message box for a failed install.
#[cfg(windows)]
fn report_failure(message: &str) {
    show_message_box(message, "Synchro Node — установка", MB_ICONERROR);
}

/// Non-Windows: write the failure to stderr (used when the workspace is built
/// on Linux, where there is no console subsystem and PowerShell is absent).
#[cfg(not(windows))]
fn report_failure(message: &str) {
    eprintln!("Synchro install failed: {message}");
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(not(synchro_bundle))]
    #[test]
    fn payload_entries_are_unique_and_named_synchro() {
        // The three components must land under well-known names.
        let names: Vec<&str> = PAYLOAD.iter().map(|(_, t)| *t).collect();
        let mut sorted = names.clone();
        sorted.sort();
        sorted.dedup();
        assert_eq!(sorted.len(), PAYLOAD.len(), "payload names must be unique");
        for name in &names {
            assert!(name.starts_with("synchro-") && name.ends_with(".exe"));
        }
    }

    #[test]
    fn vbs_quote_doubles_double_quotes() {
        #[cfg(windows)]
        {
            assert_eq!(vbs_quote(r#"C:\a"b\Synchro"#), r#"C:\a""b\Synchro"#);
        }
    }
}
