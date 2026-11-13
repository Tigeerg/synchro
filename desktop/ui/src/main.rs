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
mod qwen3;
mod tts;
mod voice;

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use slint::winit_030::WinitWindowAccessor;
use slint::ComponentHandle;
use synchro_ipc::client::IpcClient;

use auth::Session;
use http::{Api, ApiError, Capability};

slint::include_modules!();

/// Where the UI writes auth/agent config and the legacy stop flag.
fn state_dir() -> PathBuf {
    synchro_ipc::state_dir()
}

fn main() -> Result<(), slint::PlatformError> {
    let ui = AppWindow::new()?;
    let dir = state_dir();
    let _ = std::fs::create_dir_all(&dir);

    // Frameless window with our own OpenCode-style caption bar on Windows.
    // Other platforms keep the native chrome for now (the custom bar is only
    // rendered when `custom-frame` is true).
    ui.set_custom_frame(cfg!(windows));

    // Drag the window from the custom title bar. `with_winit_window` only works
    // inside the event loop (our callbacks run there), so guard on it.
    {
        let weak = ui.as_weak();
        ui.on_window_drag(move || {
            if let Some(ui) = weak.upgrade() {
                ui.window().with_winit_window(|w| {
                    let _ = w.drag_window();
                });
            }
        });
    }
    {
        let weak = ui.as_weak();
        ui.on_window_minimize(move || {
            if let Some(ui) = weak.upgrade() {
                ui.window().set_minimized(true);
            }
        });
    }
    {
        let weak = ui.as_weak();
        ui.on_toggle_fullscreen(move || {
            if let Some(ui) = weak.upgrade() {
                let now = ui.window().is_fullscreen();
                ui.window().set_fullscreen(!now);
                ui.set_is_fullscreen(!now);
            }
        });
    }
    ui.on_window_close(|| {
        tts::shutdown_silero();
        let _ = slint::quit_event_loop();
    });

    // Back the Ctrl+V paste shortcut that every text field handles in its
    // FocusScope capture phase: read the system clipboard via arboard (the same
    // mechanism the visible "Вставить" button uses). Returns "" when there is
    // nothing to paste.
    ClipboardText::get(&ui).on_read_clipboard(|| -> slint::SharedString {
        let mut clipboard = match arboard::Clipboard::new() {
            Ok(c) => c,
            Err(_) => return "".into(),
        };
        clipboard.get_text().unwrap_or_default().into()
    });
    ClipboardText::get(&ui).on_write_clipboard(|text| {
        if let Ok(mut clipboard) = arboard::Clipboard::new() {
            let _ = clipboard.set_text(text.to_string());
        }
    });

    // Explicit paste/clear for the multi-line test phrase (the built-in
    // TextInput does not reliably forward Ctrl+V on Windows).
    {
        let weak = ui.as_weak();
        ui.on_paste_test_text(move || {
            if let Some(ui) = weak.upgrade() {
                if let Ok(mut clipboard) = arboard::Clipboard::new() {
                    if let Ok(text) = clipboard.get_text() {
                        if !text.trim().is_empty() {
                            ui.set_test_text(text.into());
                        }
                    }
                }
            }
        });
    }
    {
        let weak = ui.as_weak();
        ui.on_clear_test_text(move || {
            if let Some(ui) = weak.upgrade() {
                ui.set_test_text("".into());
            }
        });
    }

    // Voice state: pre-fill "installed" when a saved config already points at
    // existing local binaries (so the button is hidden once set up).
    apply_voice_state(&ui, &dir);

    // Packages screen: Qwen3-TTS runs natively on Windows and Linux through
    // llama.cpp (`llama-tts`, GGUF) - no WSL needed.
    ui.set_qwen3_available(true);
    apply_qwen3_state(&ui, &dir);
    // Dev/screenshot helper: open a specific settings tab (SYNCHRO_START_TAB=0..3).
    if let Ok(tab) = std::env::var("SYNCHRO_START_TAB") {
        if let Ok(n) = tab.parse::<i32>() {
            ui.set_active_tab(n);
        }
    }
    if let Ok(model) = std::env::var("SYNCHRO_START_MODEL") {
        if let Ok(n) = model.parse::<i32>() {
            ui.set_test_model(n);
        }
    }

    // --- packages: install Qwen3-TTS (engine + model) with progress ---
    let weak = ui.as_weak();
    ui.on_enable_qwen3(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_qwen3_busy(true);
            ui.set_qwen3_installed(false);
            ui.set_qwen3_progress(0.0);
            ui.set_qwen3_status("Начинаю установку…".into());
        }
        let weak = weak.clone();
        std::thread::spawn(move || {
            let state = state_dir();
            let result = qwen3::install(&state, |msg, fraction| {
                let weak = weak.clone();
                let owned = msg.to_string();
                let _ = slint::invoke_from_event_loop(move || {
                    if let Some(ui) = weak.upgrade() {
                        ui.set_qwen3_status(owned.into());
                        ui.set_qwen3_progress(fraction);
                    }
                });
            });
            let _ = slint::invoke_from_event_loop(move || {
                let Some(ui) = weak.upgrade() else {
                    return;
                };
                ui.set_qwen3_busy(false);
                match result {
                    Ok(paths) => match auth::save_qwen3_paths(&state_dir(), &paths) {
                        Ok(()) => {
                            ui.set_qwen3_installed(true);
                            ui.set_qwen3_progress(1.0);
                            ui.set_qwen3_status(
                                "Qwen3-TTS установлен. Перезапустите агент, чтобы включить синтез."
                                    .into(),
                            );
                        }
                        Err(error) => {
                            ui.set_qwen3_installed(false);
                            ui.set_qwen3_status(
                                format!("Файлы готовы, но не удалось сохранить настройки: {error}")
                                    .into(),
                            );
                        }
                    },
                    Err(error) => {
                        ui.set_qwen3_installed(false);
                        ui.set_qwen3_progress(0.0);
                        ui.set_qwen3_status(
                            format!("Не удалось установить Qwen3-TTS: {error}").into(),
                        );
                    }
                }
            });
        });
    });

    // --- packages: local synthesis test (phrase + model + voice) ---
    {
        let weak = ui.as_weak();
        ui.on_test_tts(move || {
            let Some(ui_now) = weak.upgrade() else {
                return;
            };
            let engine = ui_now.get_test_model();
            let text = ui_now.get_test_text().to_string();
            ui_now.set_test_busy(true);
            ui_now.set_test_status("Синтезирую…".into());
            let weak = weak.clone();
            std::thread::spawn(move || {
                let state = state_dir();
                let out = tts::test_output_path(&state);
                let result = auth::read_agent_config(&state)
                    .ok_or_else(|| "Настройки не найдены".to_string())
                    .and_then(|cfg| {
                        let speaker = if engine == 2 {
                            Some(tts::selected_silero_voice(&state))
                        } else {
                            cfg.qwen3_speaker_file.clone()
                        };
                        tts::synthesize(&state, &cfg, engine, &text, speaker.as_deref(), &out)
                    });
                let _ = slint::invoke_from_event_loop(move || {
                    let Some(ui) = weak.upgrade() else {
                        return;
                    };
                    ui.set_test_busy(false);
                    match result {
                        Ok(()) => {
                            ui.set_can_play(true);
                            ui.set_test_status("Готово — воспроизвожу".into());
                            tts::play(&out);
                        }
                        Err(error) => ui.set_test_status(error.into()),
                    }
                });
            });
        });
    }
    {
        let weak = ui.as_weak();
        ui.on_play_last(move || {
            let state = state_dir();
            let out = tts::test_output_path(&state);
            if out.is_file() {
                tts::play(&out);
                if let Some(ui) = weak.upgrade() {
                    ui.set_test_status("Воспроизвожу".into());
                }
            } else if let Some(ui) = weak.upgrade() {
                ui.set_test_status("Сначала синтезируйте фразу".into());
            }
        });
    }
    {
        let weak = ui.as_weak();
        ui.on_select_voice(move |idx| {
            let state = state_dir();
            let voices = tts::list_voices(&state);
            if let Some(v) = voices.get(idx.max(0) as usize) {
                let _ = auth::save_qwen3_speaker_file(&state, Some(&v.path));
                if let Some(ui) = weak.upgrade() {
                    apply_voices(&ui, &state);
                    ui.set_test_status(format!("Голос: {}", v.name).into());
                }
            }
        });
    }
    {
        let weak = ui.as_weak();
        ui.on_select_piper_voice(move |idx| {
            let state = state_dir();
            let voices = tts::list_piper_voices(&state);
            if let Some(v) = voices.get(idx.max(0) as usize) {
                let _ = auth::save_piper_voice(&state, Some(&v.path));
                if let Some(ui) = weak.upgrade() {
                    apply_voices(&ui, &state);
                    ui.set_test_status(format!("Голос Piper: {}", v.name).into());
                }
            }
        });
    }
    {
        let weak = ui.as_weak();
        ui.on_select_silero_voice(move |idx| {
            let state = state_dir();
            let voices = tts::list_silero_voices();
            if let Some(v) = voices.get(idx.max(0) as usize) {
                let _ = tts::save_silero_voice(&state, &v.path);
                if let Some(ui) = weak.upgrade() {
                    apply_voices(&ui, &state);
                    ui.set_test_status(format!("Голос Silero: {}", v.name).into());
                }
            }
        });
    }
    {
        let weak = ui.as_weak();
        ui.on_save_voice_ref(move |path| {
            let state = state_dir();
            let path = path.trim().to_string();
            let result = auth::save_qwen3_speaker_file(&state, Some(path.as_str()));
            if let Some(ui) = weak.upgrade() {
                match result {
                    Ok(()) => {
                        apply_voices(&ui, &state);
                        ui.set_test_status(
                            if path.is_empty() {
                                "Голос сброшен к встроенному"
                            } else {
                                "Голос сохранён"
                            }
                            .into(),
                        );
                    }
                    Err(error) => {
                        ui.set_test_status(format!("Не удалось сохранить голос: {error}").into())
                    }
                }
            }
        });
    }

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
                    }
                    Err(_) => {
                        apply_status(&ui, 0, "Агент не запущен", "Нажмите «Запустить агент»");
                        ui.set_device_id("".into());
                        return;
                    }
                }
            }

            let ipc = guard.as_mut().expect("client present after connect");
            match ipc.read_status() {
                Ok(Some(status)) => {
                    // Three clear states driven by the agent's server feed:
                    // only `connected` is green/"онлайн". Everything else while
                    // the process is alive is amber "процесс запущен".
                    let (level, label, detail) = match status.state.as_str() {
                        "connected" => (
                            2,
                            "Подключено".to_string(),
                            "Подключено к серверу".to_string(),
                        ),
                        "disconnected" => (
                            1,
                            "Процесс запущен, нет связи с сервером".to_string(),
                            "Нет связи с сервером — проверьте интернет".to_string(),
                        ),
                        "stopped" => (
                            1,
                            "Процесс запущен".to_string(),
                            "Задачи остановлены".to_string(),
                        ),
                        _ => (1, "Процесс запущен".to_string(), status.detail.clone()),
                    };
                    apply_status(&ui, level, &label, &detail);
                    ui.set_device_id(status.device_id.clone().unwrap_or_default().into());
                }
                Ok(None) => {
                    // Socket idle: keep the current display, nothing to do.
                }
                Err(_) => {
                    // Agent went away; reconnect next tick.
                    *guard = None;
                    apply_status(&ui, 0, "Агент не запущен", "Нажмите «Запустить агент»");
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

    // --- device settings: paste a connection key from the system clipboard ---
    let weak = ui.as_weak();
    ui.on_paste_key(move || {
        let Some(ui) = weak.upgrade() else {
            return;
        };
        let mut clipboard = match arboard::Clipboard::new() {
            Ok(c) => c,
            Err(_) => {
                ui.set_device_msg("Не удалось открыть буфер обмена".into());
                return;
            }
        };
        let text = clipboard.get_text();
        match text {
            Ok(txt) => {
                let tidy: String = txt.trim().to_string();
                if tidy.is_empty() {
                    ui.set_device_msg("Буфер обмена пуст".into());
                } else {
                    ui.set_device_key_input(tidy.into());
                }
            }
            Err(_) => {
                ui.set_device_msg("В буфере обмена нет текста".into());
            }
        }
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

    // --- enable voice: download + unpack Piper & whisper, persist the paths ---
    let weak = ui.as_weak();
    ui.on_enable_voice(move || {
        if let Some(ui) = weak.upgrade() {
            ui.set_voice_busy(true);
            ui.set_voice_installed(false);
            ui.set_voice_progress(0.0);
            ui.set_voice_status("Начинаю установку…".into());
        }
        let weak = weak.clone();
        std::thread::spawn(move || {
            let state = state_dir();
            // Stream progress back to the window as files download/unpack.
            let result = voice::install_voice(&state, |msg, fraction| {
                let weak = weak.clone();
                let owned = msg.to_string();
                let _ = slint::invoke_from_event_loop(move || {
                    if let Some(ui) = weak.upgrade() {
                        ui.set_voice_status(owned.into());
                        ui.set_voice_progress(fraction);
                    }
                });
            });
            let _ = slint::invoke_from_event_loop(move || {
                let Some(ui) = weak.upgrade() else {
                    return;
                };
                ui.set_voice_busy(false);
                match result {
                    Ok(paths) => match auth::save_voice_paths(&state_dir(), &paths) {
                        Ok(()) => {
                            ui.set_voice_installed(true);
                            ui.set_voice_progress(1.0);
                            ui.set_voice_status(
                                "Голос установлен. Перезапустите агент, чтобы начать говорить.".into(),
                            );
                        }
                        Err(error) => {
                            ui.set_voice_installed(false);
                            ui.set_voice_status(
                                format!("Файлы готовы, но не удалось сохранить настройки: {error}").into(),
                            );
                        }
                    },
                    Err(error) => {
                        ui.set_voice_installed(false);
                        ui.set_voice_progress(0.0);
                        ui.set_voice_status(
                            format!("Не удалось установить голос: {error}. Проверьте интернет и повторите.").into(),
                        );
                    }
                }
            });
        });
    });

    ui.run()
}

/// Update the connection-status fields on the window.
///
/// `level` is the connection severity drawn by the status indicator:
/// 0 = agent not running, 1 = process up but no server link, 2 = connected.
/// Only level 2 must ever show green/"онлайн".
fn apply_status(ui: &AppWindow, level: i32, status: &str, detail: &str) {
    ui.set_conn_state(level);
    ui.set_agent_running(level > 0);
    ui.set_status(status.into());
    ui.set_detail(detail.into());
}

/// Reflect the persisted voice config into the window on startup.
fn apply_voice_state(ui: &AppWindow, dir: &std::path::Path) {
    let installed = auth::read_agent_config(dir)
        .map(|cfg| voice::is_installed(&cfg))
        .unwrap_or(false);
    ui.set_voice_installed(installed);
    ui.set_voice_status(
        if installed {
            "Голос установлен"
        } else {
            "Не установлен — скачается локально (~100 МБ)"
        }
        .into(),
    );
}

/// Reflect the persisted Qwen3-TTS installation and the reference voices.
fn apply_qwen3_state(ui: &AppWindow, dir: &std::path::Path) {
    let cfg = auth::read_agent_config(dir);
    let installed = cfg.as_ref().map(qwen3::is_installed).unwrap_or(false);
    ui.set_qwen3_installed(installed);
    ui.set_qwen3_status(
        if installed {
            "Qwen3-TTS установлен"
        } else {
            "Модель ~1.5 ГБ (Q4 + mmproj)."
        }
        .into(),
    );
    if let Some(path) = cfg.as_ref().and_then(|c| c.qwen3_speaker_file.clone()) {
        ui.set_voice_ref_input(path.into());
    }
    ui.set_test_status("".into());
    ui.set_can_play(tts::test_output_path(dir).is_file());
    apply_voices(ui, dir);
}

/// Rebuild the selectable voice lists: Qwen3 references (built-in +
/// `qwen3/voices/*.wav`) and Piper voices (`piper/voices/*.onnx`).
fn apply_voices(ui: &AppWindow, state: &std::path::Path) {
    let cfg = auth::read_agent_config(state);
    let selected_q = cfg.as_ref().and_then(|c| c.qwen3_speaker_file.clone());
    let selected_p = cfg.as_ref().and_then(|c| c.piper_voice.clone());

    let q_voices = tts::list_voices(state);
    let q_records: Vec<VoiceRecord> = q_voices
        .iter()
        .map(|v| VoiceRecord {
            name: v.name.clone().into(),
            path: v.path.clone().into(),
            active: match &selected_q {
                Some(sel) => sel == &v.path,
                None => v.path.ends_with("qwen3-ref-ru.wav"),
            },
        })
        .collect();
    ui.set_voices(q_records.as_slice().into());

    let mut p_voices = tts::list_piper_voices(state);
    if let Some(sp) = &selected_p {
        if !p_voices.iter().any(|v| &v.path == sp) {
            p_voices.insert(0, tts::voice_from_path(sp));
        }
    }
    let sel_file = selected_p.as_deref().and_then(|p| {
        std::path::Path::new(p)
            .file_name()
            .map(|s| s.to_string_lossy().into_owned())
    });
    let p_records: Vec<VoiceRecord> = p_voices
        .iter()
        .enumerate()
        .map(|(index, v)| VoiceRecord {
            name: v.name.clone().into(),
            path: v.path.clone().into(),
            active: match &sel_file {
                Some(name) => v.path.ends_with(name),
                None => index == 0,
            },
        })
        .collect();
    ui.set_piper_voices(p_records.as_slice().into());

    let selected_s = tts::selected_silero_voice(state);
    let s_records: Vec<VoiceRecord> = if tts::is_silero_installed(state) {
        tts::list_silero_voices()
            .iter()
            .map(|v| VoiceRecord {
                name: v.name.clone().into(),
                path: v.path.clone().into(),
                active: v.path == selected_s,
            })
            .collect()
    } else {
        Vec::new()
    };
    ui.set_silero_voices(s_records.as_slice().into());
}

/// Populate the identity/status fields once a session is ready (the live timer
/// overwrites the state shortly after).
fn apply_session(ui: &AppWindow, sess: &Session) {
    ui.set_device_id(sess.device_id.clone().into());
    apply_status(ui, 0, "Агент не запущен", "Нажмите «Запустить агент»");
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
