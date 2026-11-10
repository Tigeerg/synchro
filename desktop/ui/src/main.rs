//! Synchro desktop client (Step 3, Э1+) — native UI via Slint.
//!
//! Two views:
//! * **Login** — server / email / password. On success the client logs in,
//!   enrolls a device, persists the session (refresh token via the OS
//!   credential store, device config in `state_dir`) and switches to the main
//!   view.
//! * **Main** — live agent status over IPC, the device list with per-row
//!   revoke, "Запустить агент" (spawns `synchro-agent` next to this exe) and
//!   "Стоп-кран".
//!
//! All HTTP runs on background threads (`reqwest::blocking`); results are
//! handed back to the UI thread through `slint::invoke_from_event_loop` so the
//! synchronous Slint loop is never blocked.

// Hide the console window on Windows (GUI-only app).
#![cfg_attr(windows, windows_subsystem = "windows")]

mod auth;
mod caps;
mod http;

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use slint::ComponentHandle;
use synchro_ipc::client::IpcClient;

use auth::Session;
use http::{Api, ApiError, Capability, Device};

slint::include_modules!();

/// Where the UI writes auth/agent config and the legacy stop flag.
fn state_dir() -> PathBuf {
    synchro_ipc::state_dir()
}

fn main() -> Result<(), slint::PlatformError> {
    let ui = AppWindow::new()?;
    let dir = state_dir();
    let _ = std::fs::create_dir_all(&dir);

    // Shared, mutably-accessible session state (tokens, server, device).
    let session: Arc<Mutex<Option<Session>>> = Arc::new(Mutex::new(None));

    // The capability catalog from the server, and the user's current selection.
    let caps_catalog: Arc<Mutex<Vec<Capability>>> = Arc::new(Mutex::new(Vec::new()));
    let caps_selection: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));

    // The connect/read cycle is blocking and short; guard it against overlap.
    let client: Arc<Mutex<Option<IpcClient>>> = Arc::new(Mutex::new(None));

    // Restore a previously signed-in session on startup.
    if let Some(sess) = auth::load_session(&dir) {
        *session.lock().unwrap() = Some(sess.clone());
        apply_session(&ui, &sess);
        ui.set_authenticated(true);
        match refresh_devices_blocking(&session) {
            Ok(devices) => set_devices(&ui, &devices),
            Err(LoggedOut::Msg(msg)) => return_to_login(&ui, &session, &msg),
        }
        if let Ok(()) = refresh_capabilities_blocking(&session, &caps_catalog, &caps_selection) {
            apply_capabilities(&ui, &caps_catalog, &caps_selection);
        }
        spawn_agent();
    }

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
                        ui.set_agent_running(true);
                    }
                    Err(_) => {
                        apply_status(&ui, "Агент не запущен", "Нажмите «Запустить агент»", false);
                        ui.set_agent_running(false);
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
                    apply_status(&ui, "Агент не запущен", "Нажмите «Запустить агент»", false);
                    ui.set_agent_running(false);
                }
            }
        },
    );

    // --- login ---
    let weak = ui.as_weak();
    let session_login = Arc::clone(&session);
    let caps_catalog_login = Arc::clone(&caps_catalog);
    let caps_selection_login = Arc::clone(&caps_selection);
    ui.on_login_requested(move |server, email, password| {
        let Some(ui) = weak.upgrade() else {
            return;
        };
        if email.trim().is_empty() || password.is_empty() {
            ui.set_login_error("Введите email и пароль".into());
            return;
        }
        let server = server.trim().to_string();
        ui.set_login_busy(true);
        ui.set_login_error("".into());
        let weak = weak.clone();
        let session = Arc::clone(&session_login);
        let caps_catalog = Arc::clone(&caps_catalog_login);
        let caps_selection = Arc::clone(&caps_selection_login);
        std::thread::spawn(move || {
            let result = do_login(&server, email.as_str(), password.as_str(), &state_dir());
            let _ = slint::invoke_from_event_loop(move || {
                let Some(ui) = weak.upgrade() else {
                    return;
                };
                match result {
                    Ok(sess) => {
                        *session.lock().unwrap() = Some(sess.clone());
                        apply_session(&ui, &sess);
                        ui.set_authenticated(true);
                        ui.set_login_busy(false);
                        match refresh_devices_blocking(&session) {
                            Ok(devices) => set_devices(&ui, &devices),
                            Err(LoggedOut::Msg(_msg)) => {}
                        }
                        if let Ok(()) =
                            refresh_capabilities_blocking(&session, &caps_catalog, &caps_selection)
                        {
                            apply_capabilities(&ui, &caps_catalog, &caps_selection);
                        }
                        spawn_agent();
                    }
                    Err(error) => {
                        ui.set_login_busy(false);
                        ui.set_login_error(error.into());
                    }
                }
            });
        });
    });

    // --- devices: refresh + revoke ---
    let weak = ui.as_weak();
    let session_refresh = Arc::clone(&session);
    ui.on_refresh_devices(move || {
        let weak = weak.clone();
        let session = Arc::clone(&session_refresh);
        std::thread::spawn(move || {
            let result = refresh_devices_blocking(&session);
            let _ = slint::invoke_from_event_loop(move || {
                let Some(ui) = weak.upgrade() else {
                    return;
                };
                match result {
                    Ok(devices) => set_devices(&ui, &devices),
                    Err(LoggedOut::Msg(msg)) => return_to_login(&ui, &session, &msg),
                }
            });
        });
    });

    let weak = ui.as_weak();
    let session_revoke = Arc::clone(&session);
    let client_revoke = Arc::clone(&client);
    ui.on_revoke_device(move |index| {
        let weak = weak.clone();
        let session = Arc::clone(&session_revoke);
        let client = Arc::clone(&client_revoke);
        std::thread::spawn(move || {
            let idx = usize::try_from(index).ok();
            let target: Option<Device> = {
                // Best-effort: fetch the device id for the clicked row.
                refresh_devices_blocking(&session)
                    .ok()
                    .and_then(|devs| idx.and_then(|i| devs.get(i).cloned()))
            };
            let revoke_result: Result<Device, LoggedOut> = match target {
                Some(dev) => {
                    let id = dev.id.clone();
                    with_valid_access(&session, |api, token| api.revoke_device(token, &id))
                        .map(|_| dev)
                }
                None => Err(LoggedOut::Msg("не удалось найти устройство".to_string())),
            };
            match revoke_result {
                Ok(dev) => {
                    let current_is_self = {
                        session
                            .lock()
                            .unwrap()
                            .as_ref()
                            .map(|s| s.device_id == dev.id)
                            .unwrap_or(false)
                    };
                    let _ = slint::invoke_from_event_loop(move || {
                        let Some(ui) = weak.upgrade() else {
                            return;
                        };
                        // Ask the daemon to stop and refresh the list.
                        let _ = stop_agent(&client);
                        if current_is_self {
                            let mut guard = session.lock().unwrap();
                            *guard = None;
                            drop(guard);
                            ui.set_authenticated(false);
                            ui.set_login_error("Устройство отключено, войдите заново".into());
                        } else {
                            match refresh_devices_blocking(&session) {
                                Ok(devices) => set_devices(&ui, &devices),
                                Err(LoggedOut::Msg(msg)) => return_to_login(&ui, &session, &msg),
                            }
                        }
                    });
                }
                Err(LoggedOut::Msg(msg)) => {
                    let _ = slint::invoke_from_event_loop(move || {
                        let Some(ui) = weak.upgrade() else {
                            return;
                        };
                        return_to_login(&ui, &session, &msg);
                    });
                }
            }
        });
    });

    // --- device settings: paste a connection key ---
    let weak = ui.as_weak();
    ui.on_connect_device(move |key| {
        let Some(ui) = weak.upgrade() else {
            return;
        };
        let key = key.trim().to_string();
        if key.is_empty() {
            ui.set_device_msg("Введите или вставьте ключ устройства".into());
            return;
        }
        let weak = weak.clone();
        std::thread::spawn(move || {
            let result = auth::save_device_key(&state_dir(), &key);
            let _ = slint::invoke_from_event_loop(move || {
                let Some(ui) = weak.upgrade() else {
                    return;
                };
                match result {
                    Ok(()) => ui
                        .set_device_msg("Ключ сохранён. Запустите или перезапустите агент.".into()),
                    Err(error) => {
                        ui.set_device_msg(format!("Не удалось сохранить ключ: {error}").into())
                    }
                }
            });
        });
    });

    // --- device settings: issue a fresh device key via the API ---
    let weak = ui.as_weak();
    let session_issue = Arc::clone(&session);
    ui.on_issue_key(move || {
        let Some(ui) = weak.upgrade() else {
            return;
        };
        ui.set_device_msg("Выпускаю новый ключ…".into());
        let weak = weak.clone();
        let session = Arc::clone(&session_issue);
        std::thread::spawn(move || {
            let result = with_valid_access(&session, |api, token| {
                let name = auth::hostname();
                api.enroll_device(token, &name)
            });
            let _ = slint::invoke_from_event_loop(move || {
                let Some(ui) = weak.upgrade() else {
                    return;
                };
                match result {
                    Ok((device, key)) => {
                        if auth::save_device_identity(&state_dir(), &device.id, &key).is_ok() {
                            if let Some(sess) = session.lock().unwrap().as_mut() {
                                sess.device_id = device.id.clone();
                            }
                            ui.set_device_msg(
                                format!("Ключ для «{}» выпущен и сохранён.", device.name).into(),
                            );
                            match refresh_devices_blocking(&session) {
                                Ok(devices) => set_devices(&ui, &devices),
                                Err(LoggedOut::Msg(msg)) => {
                                    return_to_login(&ui, &session, &msg);
                                }
                            }
                        } else {
                            ui.set_device_msg(
                                "Ключ выпущен, но не удалось сохранить настройки".into(),
                            );
                        }
                    }
                    Err(LoggedOut::Msg(msg)) => {
                        ui.set_device_msg(msg.into());
                    }
                }
            });
        });
    });

    // --- device settings: reload the capability catalog ---
    let weak = ui.as_weak();
    let session_caps = Arc::clone(&session);
    let caps_catalog_refresh = Arc::clone(&caps_catalog);
    let caps_selection_refresh = Arc::clone(&caps_selection);
    ui.on_refresh_capabilities(move || {
        let weak = weak.clone();
        let session = Arc::clone(&session_caps);
        let catalog = Arc::clone(&caps_catalog_refresh);
        let selection = Arc::clone(&caps_selection_refresh);
        std::thread::spawn(move || {
            let result = refresh_capabilities_blocking(&session, &catalog, &selection);
            let _ = slint::invoke_from_event_loop(move || {
                let Some(ui) = weak.upgrade() else {
                    return;
                };
                match result {
                    Ok(()) => {
                        apply_capabilities(&ui, &catalog, &selection);
                        ui.set_device_msg("Каталог возможностей обновлён".into());
                    }
                    Err(LoggedOut::Msg(msg)) => return_to_login(&ui, &session, &msg),
                }
            });
        });
    });

    // --- device settings: toggle a capability checkbox (UI thread) ---
    let weak = ui.as_weak();
    let caps_catalog_toggle = Arc::clone(&caps_catalog);
    let caps_selection_toggle = Arc::clone(&caps_selection);
    ui.on_toggle_capability(move |idx, checked| {
        let idx = usize::try_from(idx).ok();
        let catalog = caps_catalog_toggle.lock().unwrap();
        let target = idx.and_then(|i| catalog.get(i)).cloned();
        drop(catalog);
        if let Some(cap) = target {
            if !cap.available {
                if let Some(ui) = weak.upgrade() {
                    apply_capabilities(&ui, &caps_catalog_toggle, &caps_selection_toggle);
                }
                return;
            }
            let mut selection = caps_selection_toggle.lock().unwrap();
            if checked {
                if !selection.contains(&cap.id) {
                    selection.push(cap.id.clone());
                }
            } else {
                selection.retain(|s| s != &cap.id);
            }
            let sanitized =
                caps::sanitize_selection(&caps_catalog_toggle.lock().unwrap(), &selection);
            *selection = sanitized.clone();
            drop(selection);
            let _ = auth::save_capabilities(&state_dir(), &sanitized);
            if let Some(ui) = weak.upgrade() {
                apply_capabilities(&ui, &caps_catalog_toggle, &caps_selection_toggle);
            }
        }
    });

    // --- launch agent ---
    let weak = ui.as_weak();
    ui.on_launch_agent(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status("Запускаю агент…".into());
            ui.set_detail("Настройка конфигурации устройства".into());
        }
        spawn_agent();
    });

    // --- stop-kran: ask the daemon (over IPC) to stop every task. ---
    let weak = ui.as_weak();
    let stop_client = Arc::clone(&client);
    ui.on_stop_requested(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_status("Останавливаю…".into());
            ui.set_detail("Отправлен сигнал остановки агенту".into());
        }
        let _ = stop_agent(&stop_client);
    });

    ui.run()
}

/// Update the three headline fields on the window.
fn apply_status(ui: &AppWindow, status: &str, detail: &str, live: bool) {
    ui.set_status(status.into());
    ui.set_detail(detail.into());
    let _ = live;
}

/// Populate the title/device fields once a session is ready.
fn apply_session(ui: &AppWindow, sess: &Session) {
    ui.set_device_id(sess.device_id.clone().into());
    ui.set_status("Готово".into());
    ui.set_detail("Запустите агент, чтобы подключаться к серверу".into());
}

/// Send "стоп-кран" to the agent over IPC (with the legacy file flag fallback).
fn stop_agent(client: &Arc<Mutex<Option<IpcClient>>>) -> Result<(), ()> {
    let mut guard = client
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    if let Some(ipc) = guard.as_mut() {
        if ipc.stop_all().is_err() {
            *guard = None;
            return Err(());
        }
    } else {
        let _ = std::fs::write(state_dir().join("agent-stop.flag"), b"stop");
        return Err(());
    }
    Ok(())
}

/// Reject flag returned by a device/API operation when the session is dead.
enum LoggedOut {
    Msg(String),
}

/// Run `f` with a valid access token, refreshing on 401. Returns the device/call
/// result, or `LoggedOut` when the refresh token is unusable.
fn with_valid_access<R, F>(session: &Arc<Mutex<Option<Session>>>, f: F) -> Result<R, LoggedOut>
where
    F: Fn(&Api, &str) -> Result<R, ApiError>,
{
    for _ in 0..2 {
        let snap = {
            let guard = session.lock().unwrap();
            guard
                .as_ref()
                .cloned()
                .ok_or_else(|| LoggedOut::Msg("не выполнена авторизация".to_string()))?
        };
        let api = Api::new(&snap.server);
        match f(&api, &snap.access_token) {
            Ok(value) => return Ok(value),
            Err(ApiError::Unauthorized) => refresh_and_store(session, &snap)?,
            Err(ApiError::Other(msg)) => return Err(LoggedOut::Msg(msg)),
        }
    }
    Err(LoggedOut::Msg("повторите попытку позже".to_string()))
}

/// Refresh the access token, persist it, and swap it into the session.
fn refresh_and_store(
    session: &Arc<Mutex<Option<Session>>>,
    snap: &Session,
) -> Result<(), LoggedOut> {
    let api = Api::new(&snap.server);
    match api.refresh(&snap.refresh_token) {
        Ok(pair) => {
            let dir = state_dir();
            let mut guard = session.lock().unwrap();
            let Some(s) = guard.as_mut() else {
                return Err(LoggedOut::Msg("не выполнена авторизация".to_string()));
            };
            s.access_token = pair.access_token;
            s.refresh_token = pair.refresh_token;
            let fresh = s.clone();
            drop(guard);
            let _ = auth::save_access_token(&dir, &fresh);
            Ok(())
        }
        Err(ApiError::Unauthorized) | Err(ApiError::Other(_)) => {
            Err(LoggedOut::Msg("Сессия истекла, войдите заново".to_string()))
        }
    }
}

/// Fetch the device list, refreshing the access token if needed.
fn refresh_devices_blocking(
    session: &Arc<Mutex<Option<Session>>>,
) -> Result<Vec<Device>, LoggedOut> {
    with_valid_access(session, |api, token| api.list_devices(token))
}

/// Fetch the capability catalog and settle the selection: reuse the value
/// already stored in the agent config when present, otherwise pick the
/// sensible defaults; sanitise against availability and persist the result so
/// the agent advertises exactly these ids on `hello`.
fn refresh_capabilities_blocking(
    session: &Arc<Mutex<Option<Session>>>,
    catalog: &Arc<Mutex<Vec<Capability>>>,
    selection: &Arc<Mutex<Vec<String>>>,
) -> Result<(), LoggedOut> {
    let caps = with_valid_access(session, |api, token| api.list_capabilities(token))?;
    let stored = auth::read_agent_config(&state_dir()).and_then(|c| {
        if c.capabilities.is_empty() {
            None
        } else {
            Some(c.capabilities)
        }
    });
    let base = stored.unwrap_or_else(|| caps::default_selection(&caps));
    let sanitized = caps::sanitize_selection(&caps, &base);
    // Non-fatal if the file write fails; the in-memory selection still applies.
    let _ = auth::save_capabilities(&state_dir(), &sanitized);
    *catalog.lock().unwrap() = caps;
    *selection.lock().unwrap() = sanitized;
    Ok(())
}

/// Reflect the catalog and current selection into the Slint capability model
/// and its status line.
fn apply_capabilities(
    ui: &AppWindow,
    catalog: &Arc<Mutex<Vec<Capability>>>,
    selection: &Arc<Mutex<Vec<String>>>,
) {
    let catalog = catalog.lock().unwrap();
    let selection = selection.lock().unwrap();
    let records: Vec<CapabilityRecord> = catalog
        .iter()
        .map(|cap| CapabilityRecord {
            id: cap.id.clone().into(),
            name: cap.name.clone().into(),
            description: cap.description.clone().into(),
            available: cap.available,
            checked: cap.available && selection.iter().any(|id| id == &cap.id),
        })
        .collect();
    ui.set_capabilities(std::rc::Rc::new(slint::VecModel::from(records)).into());
    ui.set_capabilities_text(caps::describe_selection(&selection).into());
}

/// Populate the Slint device model from server records.
fn set_devices(ui: &AppWindow, devices: &[Device]) {
    let records: Vec<DeviceRecord> = devices
        .iter()
        .map(|d| DeviceRecord {
            id: d.id.clone().into(),
            name: d.name.clone().into(),
            meta: format_last_used(&d.last_used_at).into(),
        })
        .collect();
    ui.set_devices(std::rc::Rc::new(slint::VecModel::from(records)).into());
}

/// Format an ISO `last_used_at` for display, tolerant of `null` and junk.
fn format_last_used(last: &Option<String>) -> String {
    let Some(value) = last else {
        return "не использовалось".to_string();
    };
    let display = value
        .replace('T', " ")
        .trim_end_matches("Z".to_string().as_str())
        .to_string();
    // Keep only the first 16 chars: "YYYY-MM-DD HH:MM".
    let cut: String = display.chars().take(16).collect();
    format!("последний раз: {cut}")
}

/// Log the user out (drop session, back to the login view).
fn return_to_login(ui: &AppWindow, session: &Arc<Mutex<Option<Session>>>, message: &str) {
    *session.lock().unwrap() = None;
    ui.set_authenticated(false);
    ui.set_login_error(message.into());
}

/// Perform login + device enrollment and persist everything.
fn do_login(server: &str, email: &str, password: &str, dir: &Path) -> Result<Session, String> {
    let api = Api::new(server);
    let pair = api.login(email, password).map_err(|e| login_message(&e))?;
    let server_ws = ws_url(server);
    let name = auth::hostname();
    let (_device, key) = api
        .enroll_device(&pair.access_token, &name)
        .map_err(|e| login_message(&e))?;
    let session = Session {
        server: server.trim_end_matches('/').to_string(),
        server_ws,
        access_token: pair.access_token,
        refresh_token: pair.refresh_token,
        device_id: _device.id.clone(),
        device_name: name,
    };
    auth::save_session(dir, &session, &key)
        .map_err(|e| format!("не удалось сохранить настройки: {e}"))?;
    Ok(session)
}

fn login_message(e: &ApiError) -> String {
    match e {
        ApiError::Unauthorized => "Неверный email или пароль".to_string(),
        ApiError::Other(msg) => msg.clone(),
    }
}

/// Derive the agent WebSocket URL from the REST origin.
fn ws_url(server: &str) -> String {
    let base = server.trim_end_matches('/');
    let scheme = if base.starts_with("https://") {
        "wss"
    } else {
        "ws"
    };
    let rest = base
        .split("://")
        .nth(1)
        .map(|s| s.split('/').next().unwrap_or(""))
        .unwrap_or("");
    format!("{scheme}://{rest}/api/v1/agent/ws")
}

/// Spawn `synchro-agent` next to this executable (no CLI args — it reads the
/// config file written during login). Idempotent per launched guard.
fn spawn_agent() {
    static LAUNCHED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
    if LAUNCHED.swap(true, std::sync::atomic::Ordering::SeqCst) {
        return;
    }
    let exe = agent_exe();
    match Command::new(&exe)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn()
    {
        Ok(_) => {}
        Err(error) => {
            // Reset so the user can retry from the button.
            LAUNCHED.store(false, std::sync::atomic::Ordering::SeqCst);
            eprintln!("failed to launch agent: {error}");
        }
    }
}

fn agent_exe() -> PathBuf {
    let dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf))
        .unwrap_or_default();
    #[cfg(windows)]
    {
        dir.join("synchro-agent.exe")
    }
    #[cfg(not(windows))]
    {
        dir.join("synchro-agent")
    }
}
