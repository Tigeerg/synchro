//! Synchro desktop client (Step 3, Э1 skeleton) — native UI via Slint.
//!
//! This is the minimal window: connection status and a "stop" (стоп-кран)
//! control. It does not talk to the server yet; wiring to the agent comes next.

slint::include_modules!();

fn main() -> Result<(), slint::PlatformError> {
    let ui = AppWindow::new()?;

    let weak = ui.as_weak();
    ui.on_stop_requested(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status("Остановлено".into());
            ui.set_detail("Все задачи остановлены (стоп-кран)".into());
        }
    });

    ui.run()
}
