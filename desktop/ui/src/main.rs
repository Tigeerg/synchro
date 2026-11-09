//! Synchro desktop client (Step 3, Э1) — native UI via Slint.
//!
//! Talks to a running `synchro-agent` over the local IPC channel
//! (`synchro-ipc`): subscribes to live status (connection state, device id,
//! active tasks) and sends "стоп-кран" on demand. If no agent is reachable the
//! window shows an offline state and writes the legacy stop-flag file as a
//! fallback.

use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use slint::ComponentHandle;
use synchro_ipc::client::IpcClient;

slint::include_modules!();

/// Where the UI may still write the legacy stop flag if IPC is unavailable.
fn state_dir() -> PathBuf {
    synchro_ipc::state_dir()
}

fn main() -> Result<(), slint::PlatformError> {
    let ui = AppWindow::new()?;
    let dir = state_dir();
    let stop_file = dir.join("agent-stop.flag");

    // The connect/read cycle is blocking and short; guard it against overlap.
    let client: Arc<Mutex<Option<IpcClient>>> = Arc::new(Mutex::new(None));

    // Periodic: (re)connect and publish the latest status snapshot.
    let weak = ui.as_weak();
    let timer_client = Arc::clone(&client);
    let timer = slint::Timer::default();
    timer.start(
        slint::TimerMode::Repeated,
        Duration::from_millis(700),
        move || {
            let Some(ui) = weak.upgrade() else {
                return;
            };
            let mut guard = timer_client
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());

            if guard.is_none() {
                match IpcClient::connect(&synchro_ipc::state_dir()) {
                    Ok(ipc) => {
                        *guard = Some(ipc);
                    }
                    Err(_) => {
                        apply_status(&ui, "Агент не запущен", "Запустите synchro-agent", false);
                        ui.set_device_id("".into());
                        ui.set_tasks_text("".into());
                        return;
                    }
                }
            }

            let ipc = guard.as_mut().expect("client present after connect");
            match ipc.read_status() {
                Ok(Some(status)) => {
                    let (label, detail) = match status.state.as_str() {
                        "connected" => ("Подключено", status.detail.clone()),
                        "stopped" => ("Остановлено", status.detail.clone()),
                        "disconnected" => ("Нет соединения", status.detail.clone()),
                        _ => ("Подключение", status.detail.clone()),
                    };
                    let tasks: Vec<String> =
                        status.tasks.iter().map(|t| t.argv.join(" ")).collect();
                    apply_status(&ui, label, &detail, true);
                    ui.set_device_id(status.device_id.clone().unwrap_or_default().into());
                    ui.set_tasks_text(tasks.join("\n").into());
                }
                Ok(None) => {
                    // Socket idle: keep the current display, nothing to do.
                }
                Err(_) => {
                    // Agent went away; reconnect next tick.
                    *guard = None;
                    apply_status(&ui, "Агент не запущен", "Запустите synchro-agent", false);
                }
            }
        },
    );

    // "Стоп-кран": ask the daemon (over IPC) to stop every task.
    let weak = ui.as_weak();
    let stop_client = Arc::clone(&client);
    ui.on_stop_requested(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status("Останавливаю…".into());
            ui.set_detail("Отправлен сигнал остановки агенту".into());
        }
        let mut guard = stop_client
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some(ipc) = guard.as_mut() {
            if ipc.stop_all().is_err() {
                // The link died mid-request; drop it so the next tick reconnects.
                *guard = None;
            }
        } else if let Err(error) = std::fs::write(&stop_file, b"stop") {
            eprintln!("failed to write stop flag: {error}");
        }
    });

    ui.run()
}

/// Update the three headline fields on the window.
fn apply_status(ui: &AppWindow, status: &str, detail: &str, live: bool) {
    ui.set_status(status.into());
    ui.set_detail(detail.into());
    let _ = live;
}
