//! OS autostart registration for `synchro-agent`.
//!
//! - Windows: a per-user HKCU `Run` registry value (no admin rights needed).
//! - Linux: a systemd *user* unit under `~/.config/systemd/user`.
//!
//! Registration is best-effort: failures are logged, never fatal. The `auto`
//! mode registers once (tracked by a marker file) so the first launch wires the
//! daemon to come back after login without prompting.

use std::path::Path;
use std::process::Command;

use tracing::{info, warn};

use crate::Args;

#[cfg(target_os = "linux")]
use std::path::PathBuf;

/// Modes accepted by the `--autostart` flag.
pub const AUTO: &str = "auto";
pub const ENABLE: &str = "on";
pub const DISABLE: &str = "off";
pub const NEVER: &str = "never";

const SERVICE_NAME: &str = "synchro-agent";

/// Entry point invoked once at startup with the parsed CLI arguments.
pub fn handle(args: &Args, state_dir: &Path) {
    match args.autostart.as_str() {
        ENABLE => match enable(args, state_dir) {
            Ok(()) => info!("autostart enabled"),
            Err(error) => warn!(%error, "failed to enable autostart"),
        },
        DISABLE => match disable() {
            Ok(()) => info!("autostart disabled"),
            Err(error) => warn!(%error, "failed to disable autostart"),
        },
        NEVER => {}
        _ => {
            // `auto` (or any unrecognised value) registers only on first run.
            if args.autostart.as_str() != AUTO {
                warn!(mode = %args.autostart, "unknown autostart mode; treating as auto");
            }
            if !state_dir.join("autostart.done").exists() {
                match enable(args, state_dir) {
                    Ok(()) => {
                        info!("autostart registered on first run");
                        let _ = std::fs::write(state_dir.join("autostart.done"), b"1");
                    }
                    Err(error) => warn!(%error, "autostart registration skipped"),
                }
            }
        }
    }
}

/// Build the full command line (exe + args + `--autostart never`).
fn invocation(args: &Args) -> anyhow::Result<String> {
    let exe = std::env::current_exe()?;
    let mut toks = vec![quote(&exe.display().to_string())];
    toks.extend(build_argv(args).into_iter().map(|a| quote(&a)));
    toks.push("--autostart".to_string());
    toks.push("never".to_string());
    Ok(toks.join(" "))
}

/// Enable autostart using the given invocation. Idempotent.
pub fn enable(args: &Args, state_dir: &Path) -> anyhow::Result<()> {
    let command_line = invocation(args)?;
    anyhow::ensure!(
        command_line.contains("--device-key"),
        "autostart requires a device key argument"
    );

    #[cfg(target_os = "windows")]
    {
        windows_enable(&command_line)?;
        let _ = state_dir;
    }

    #[cfg(target_os = "linux")]
    {
        linux_enable(&command_line, state_dir)?;
    }

    #[cfg(not(any(target_os = "windows", target_os = "linux")))]
    {
        let _ = (state_dir, command_line);
        anyhow::bail!("autostart unsupported on this platform");
    }

    Ok(())
}

/// Disable autostart. Idempotent.
pub fn disable() -> anyhow::Result<()> {
    #[cfg(target_os = "windows")]
    {
        windows_disable()?;
    }

    #[cfg(target_os = "linux")]
    {
        linux_disable()?;
    }

    #[cfg(not(any(target_os = "windows", target_os = "linux")))]
    {
        anyhow::bail!("autostart unsupported on this platform");
    }

    Ok(())
}

/// The agent's own CLI tokens (device key is an arg token, never logged).
/// Called only after `resolve_endpoint` has guaranteed `server`/`device_key`.
pub fn build_argv(args: &Args) -> Vec<String> {
    let server = args.server.as_deref().unwrap_or_default();
    let device_key = args.device_key.as_deref().unwrap_or_default();
    let mut argv = vec![
        format!("--server={server}"),
        format!("--device-key={device_key}"),
        format!("--name={}", args.name),
        format!("--root={}", args.root.display()),
        format!("--max-output-bytes={}", args.max_output_bytes),
        format!("--default-timeout={}", args.default_timeout),
    ];
    for allow in &args.allow_commands {
        argv.push(format!("--allow-command={allow}"));
    }
    argv
}

/// Quote a single argv token for a Windows command line.
fn quote(token: &str) -> String {
    if token.is_empty() {
        return "\"\"".to_string();
    }
    if !token.contains([' ', '"', '(', ')']) {
        return token.to_string();
    }
    let escaped = token.replace('"', "\\\"");
    format!("\"{escaped}\"")
}

// ---------------------------------------------------------------------------
// Windows (HKCU Run key)
// ---------------------------------------------------------------------------

#[cfg(target_os = "windows")]
fn windows_run_args() -> Vec<String> {
    vec![
        "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run".to_string(),
        "/v".into(),
        SERVICE_NAME.into(),
    ]
}

#[cfg(target_os = "windows")]
fn windows_enable(command_line: &str) -> anyhow::Result<()> {
    let mut args = vec!["add".to_string()];
    args.extend(windows_run_args());
    args.push("/t".into());
    args.push("REG_SZ".into());
    args.push("/d".into());
    args.push(command_line.to_string());
    args.push("/f".into());
    let output = Command::new("reg").args(&args).output()?;
    if !output.status.success() {
        anyhow::bail!(
            "reg add failed: {}",
            String::from_utf8_lossy(&output.stderr).trim()
        );
    }
    Ok(())
}

#[cfg(target_os = "windows")]
fn windows_disable() -> anyhow::Result<()> {
    let mut args = vec!["delete".to_string()];
    args.extend(windows_run_args());
    args.push("/f".into());
    match Command::new("reg").args(&args).output() {
        Ok(_) => Ok(()), // absent value also cleanly resolved as idempotent
        Err(error) => anyhow::bail!("reg delete failed: {error}"),
    }
}

// ---------------------------------------------------------------------------
// Linux (systemd user unit)
// ---------------------------------------------------------------------------

#[cfg(target_os = "linux")]
fn linux_unit_path() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_default();
    PathBuf::from(home)
        .join(".config")
        .join("systemd")
        .join("user")
        .join(format!("{SERVICE_NAME}.service"))
}

#[cfg(target_os = "linux")]
fn unit_contents(command_line: &str) -> String {
    // The command line already ends with `--autostart never`.
    let exec = command_line.trim_end();
    format!(
        "[Unit]\n\
         Description=Synchro desktop agent (Step 3)\n\
         After=network-online.target\n\
         Wants=network-online.target\n\
         \n\
         [Service]\n\
         Type=simple\n\
         ExecStart={exec}\n\
         Restart=always\n\
         RestartSec=10\n\
         # The agent clears the environment for child processes.\n\
         Environment=PATH=/usr/local/bin:/usr/bin:/bin\n\
         \n\
         [Install]\n\
         WantedBy=default.target\n"
    )
}

#[cfg(target_os = "linux")]
fn linux_enable(command_line: &str, state_dir: &Path) -> anyhow::Result<()> {
    let unit = linux_unit_path();
    let parent = unit.parent().expect("unit path has a parent");
    std::fs::create_dir_all(parent)?;
    std::fs::write(&unit, unit_contents(command_line))?;
    let _ = state_dir;
    run_systemctl(&["daemon-reload"])?;
    run_systemctl(&["enable", "--now", SERVICE_NAME])?;
    Ok(())
}

#[cfg(target_os = "linux")]
fn linux_disable() -> anyhow::Result<()> {
    let _ = run_systemctl(&["disable", "--now", SERVICE_NAME]);
    let _ = std::fs::remove_file(linux_unit_path());
    Ok(())
}

#[cfg(target_os = "linux")]
fn run_systemctl(args: &[&str]) -> anyhow::Result<()> {
    let output = Command::new("systemctl")
        .arg("--user")
        .args(args)
        .output()?;
    if !output.status.success() {
        anyhow::bail!(
            "systemctl {} failed: {}",
            args.join(" "),
            String::from_utf8_lossy(&output.stderr).trim()
        );
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn quote_basic_and_space() {
        assert_eq!(quote("git"), "git");
        assert_eq!(quote(""), "\"\"");
        assert_eq!(quote("C:\\Program Files\\x"), "\"C:\\Program Files\\x\"");
    }

    #[test]
    fn quote_escapes_internal_quotes() {
        assert_eq!(quote("a\"b"), "\"a\\\"b\"");
    }

    #[test]
    fn build_argv_contains_allow_commands_and_key() {
        let args = sample_args();
        let argv = build_argv(&args);
        assert!(argv.iter().any(|a| a.contains("--allow-command=git")));
        assert!(argv.iter().any(|a| a.contains("--allow-command=python")));
        // The device key is intentionally part of the autostart command line:
        // that is how the daemon obtains its credentials at logon.
        assert!(argv.iter().any(|a| a == "--device-key=SUPERSECRET"));
    }

    #[test]
    fn invocation_flag_is_never_autostart() {
        let args = sample_args();
        let cmd = invocation(&args).unwrap();
        // After an autostart-managed launch we must not re-register.
        assert!(cmd.contains("--autostart never"));
    }

    fn sample_args() -> Args {
        Args {
            server: Some("wss://example/api/v1/agent/ws".into()),
            device_key: Some("SUPERSECRET".into()),
            name: "desktop".into(),
            root: std::path::PathBuf::from("/work"),
            allow_commands: vec!["git".into(), "python".into()],
            allow_mcp_tools: vec!["speech.stt".into()],
            capabilities: vec!["code.compile".into()],
            max_output_bytes: 100,
            default_timeout: 60,
            autostart: "never".into(),
        }
    }
}
