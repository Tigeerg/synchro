//! Synchro desktop client (Step 3, Э1) — native UI via Slint.
//!
//! Reads the agent's status file (written by `synchro-agent`) and lets the user
//! trigger the "стоп-кран" by creating a stop flag file. No web view, no Python.

use std::path::PathBuf;
use std::time::Duration;

use slint::ComponentHandle;

slint::include_modules!();

fn state_dir() -> PathBuf {
    if let Some(dir) = std::env::var_os("LOCALAPPDATA") {
        return PathBuf::from(dir).join("Synchro");
    }
    if let Some(dir) = std::env::var_os("XDG_RUNTIME_DIR") {
        return PathBuf::from(dir).join("synchro");
    }
    std::env::temp_dir().join("synchro")
}

fn main() -> Result<(), slint::PlatformError> {
    let ui = AppWindow::new()?;
    let dir = state_dir();
    let status_file = dir.join("agent-status.json");
    let stop_file = dir.join("agent-stop.flag");

    // Poll the agent status file every second.
    let weak = ui.as_weak();
    let status_path = status_file.clone();
    let timer = slint::Timer::default();
    timer.start(
        slint::TimerMode::Repeated,
        Duration::from_secs(1),
        move || {
            let Some(ui) = weak.upgrade() else {
                return;
            };
            match std::fs::read_to_string(&status_path) {
                Ok(text) => {
                    let value: serde_json::Value =
                        serde_json::from_str(&text).unwrap_or(serde_json::Value::Null);
                    let state = value
                        .get("state")
                        .and_then(|v| v.as_str())
                        .unwrap_or("unknown");
                    let detail = value.get("detail").and_then(|v| v.as_str()).unwrap_or("");
                    let (label, hint) = match state {
                        "connected" => ("Подключено", detail.to_string()),
                        "stopped" => ("Остановлено", detail.to_string()),
                        "disconnected" => ("Нет соединения", detail.to_string()),
                        _ => ("Агент не запущен", detail.to_string()),
                    };
                    ui.set_status(label.into());
                    ui.set_detail(hint.into());
                }
                Err(_) => {
                    ui.set_status("Агент не запущен".into());
                    ui.set_detail("Запустите synchro-agent".into());
                }
            }
        },
    );

    let weak = ui.as_weak();
    ui.on_stop_requested(move || {
        if let Err(error) = std::fs::write(&stop_file, b"stop") {
            eprintln!("failed to write stop flag: {error}");
        }
        if let Some(ui) = weak.upgrade() {
            ui.set_status("Останавливаю…".into());
            ui.set_detail("Отправлен сигнал остановки агенту".into());
        }
    });

    ui.run()
}
