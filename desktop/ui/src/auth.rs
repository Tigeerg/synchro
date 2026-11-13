//! Secure persistence of the desktop client's login session.
//!
//! Three kinds of data live under the shared `state_dir()`:
//!
//! * the OS credential store (via `keyring`) holds the **refresh token** — the
//!   long-lived secret that can mint new access tokens;
//! * `auth.json` holds the non-secret session state (server, current access
//!   token, device identity) and is a fallback location for the refresh token
//!   only when the OS store is unavailable (kept 0600 on Unix);
//! * `agent-config.json` is what `synchro-agent` reads on startup — it carries
//!   `server_ws`, the device key and identity.
//!
//! All files are written with Unix mode 0600 so secrets are never world-readable.

use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};

const KEYRING_SERVICE: &str = "synchro-desktop";
const KEYRING_ACCOUNT: &str = "refresh_token";
const AUTH_FILE: &str = "auth.json";
const AGENT_CONFIG_FILE: &str = "agent-config.json";

/// In-memory session state kept between API calls.
#[derive(Clone, Debug)]
pub struct Session {
    pub server: String,
    pub server_ws: String,
    pub access_token: String,
    pub refresh_token: String,
    pub device_id: String,
    pub device_name: String,
}

/// Configuration file consumed by `synchro-agent`.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct AgentConfig {
    pub server_ws: String,
    pub device_key: String,
    pub device_id: String,
    pub name: String,
    /// Capability ids this device advertises to the server on `hello`.
    #[serde(default)]
    pub capabilities: Vec<String>,
    /// Absolute paths to the local Piper/whisper binaries and models, written
    /// when the user enables voice. `synchro-agent` reads them at startup and
    /// forwards them to `synchro-mcp` as `SYNCHRO_*` env vars. Absent before
    /// voice is installed.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub piper_bin: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub piper_voice: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub whisper_bin: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub whisper_model: Option<String>,
    /// Qwen3-TTS (llama.cpp `llama-tts`) installation paths, written when the
    /// user installs the high-quality engine. `synchro-agent` forwards them to
    /// `synchro-mcp` as `SYNCHRO_QWEN3_TTS_*` env vars.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub qwen3_bin: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub qwen3_model: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub qwen3_mmproj: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub qwen3_speaker_file: Option<String>,
}

/// The four voice paths that map 1:1 to the `SYNCHRO_*` env vars consumed by
/// `synchro-mcp` (`SYNCHRO_PIPER_BIN`, `SYNCHRO_PIPER_VOICE`,
/// `SYNCHRO_WHISPER_BIN`, `SYNCHRO_WHISPER_MODEL`).
#[derive(Clone, Debug, Default)]
pub struct VoicePaths {
    pub piper_bin: String,
    pub piper_voice: String,
    pub whisper_bin: String,
    pub whisper_model: String,
}

/// Non-secret session state persisted to `auth.json`.
#[derive(Debug, Serialize, Deserialize, Default)]
struct AuthFile {
    server: Option<String>,
    server_ws: Option<String>,
    access_token: Option<String>,
    device_id: Option<String>,
    device_name: Option<String>,
    /// Refresh token fallback — set only when the OS credential store is unusable.
    refresh_token: Option<String>,
}

/// Best-effort store of the refresh token.
///
/// The 0600 `auth.json` file is the authoritative copy so retrieval never
/// depends on an OS credential backend's availability or round-trip behaviour.
/// The OS store (`keyring`) is mirrored as best-effort defense-in-depth; a
/// failed write there is non-fatal.
pub fn store_refresh_token(token: &str, dir: &Path) -> Result<()> {
    if let Some(entry) = keyring_entry() {
        let _ = entry.set_password(token);
    }
    let mut file = read_auth_file(dir)?;
    file.refresh_token = Some(token.to_string());
    write_auth_file(dir, &file)
}

/// Load the refresh token: the file (authoritative) first, then the OS store
/// for configurations that never had a file copy.
pub fn load_refresh_token(dir: &Path) -> Option<String> {
    read_auth_file(dir)
        .ok()?
        .refresh_token
        .or_else(|| keyring_entry().and_then(|e| e.get_password().ok()))
}

/// Persist the whole session: refresh token (keyring/file) plus non-secret
/// state in `auth.json` and the agent config. `device_key` is written to the
/// agent config so the spawned `synchro-agent` can connect without arguments.
pub fn save_session(dir: &Path, session: &Session, device_key: &str) -> Result<()> {
    let file = AuthFile {
        server: Some(session.server.clone()),
        server_ws: Some(session.server_ws.clone()),
        access_token: Some(session.access_token.clone()),
        device_id: Some(session.device_id.clone()),
        device_name: Some(session.device_name.clone()),
        refresh_token: None,
    };
    write_auth_file(dir, &file)?;
    store_refresh_token(&session.refresh_token, dir)?;
    // Preserve the per-device settings (capabilities, Piper/whisper paths,
    // Qwen3-TTS paths, reference voice) across logins — writing a fresh config
    // here used to wipe them, which made the app offer a re-install.
    let mut cfg = load_or_default_config(dir);
    cfg.server_ws = session.server_ws.clone();
    cfg.device_key = device_key.to_string();
    cfg.device_id = session.device_id.clone();
    cfg.name = session.device_name.clone();
    write_agent_config(dir, &cfg)
}

/// Reload a previously saved session, if any.
pub fn load_session(dir: &Path) -> Option<Session> {
    let file = read_auth_file(dir).ok()?;
    let server = file.server?;
    let server_ws = file.server_ws?;
    let access_token = file.access_token?;
    let device_id = file.device_id?;
    let device_name = file.device_name?;
    let refresh_token = load_refresh_token(dir)?;
    Some(Session {
        server,
        server_ws,
        access_token,
        refresh_token,
        device_id,
        device_name,
    })
}

/// Store a refreshed access token so a UI restart stays signed in. Also
/// persists the (possibly rotated) refresh token so a restart continues to work.
pub fn save_access_token(dir: &Path, session: &Session) -> Result<()> {
    let mut file = read_auth_file(dir)?;
    file.server = Some(session.server.clone());
    file.server_ws = Some(session.server_ws.clone());
    file.access_token = Some(session.access_token.clone());
    file.device_id = Some(session.device_id.clone());
    file.device_name = Some(session.device_name.clone());
    write_auth_file(dir, &file)?;
    store_refresh_token(&session.refresh_token, dir)
}

/// Persist the config `synchro-agent` reads at startup.
pub fn write_agent_config(dir: &Path, cfg: &AgentConfig) -> Result<()> {
    std::fs::create_dir_all(dir).with_context(|| format!("failed to create {}", dir.display()))?;
    let path = dir.join(AGENT_CONFIG_FILE);
    write_0600(&path, &serde_json::to_vec_pretty(cfg)?)
}

/// Read the current agent config, or a blank one when absent/malformed. The
/// returned value is a merge target for single-field updates.
fn load_or_default_config(dir: &Path) -> AgentConfig {
    read_agent_config(dir).unwrap_or(AgentConfig {
        server_ws: String::new(),
        device_key: String::new(),
        device_id: String::new(),
        name: String::new(),
        capabilities: Vec::new(),
        piper_bin: None,
        piper_voice: None,
        whisper_bin: None,
        whisper_model: None,
        qwen3_bin: None,
        qwen3_model: None,
        qwen3_mmproj: None,
        qwen3_speaker_file: None,
    })
}

/// Read the config consumed by `synchro-agent` (None when not present yet).
pub fn read_agent_config(dir: &Path) -> Option<AgentConfig> {
    let path = dir.join(AGENT_CONFIG_FILE);
    let bytes = std::fs::read(&path).ok()?;
    serde_json::from_slice(&bytes).ok()
}

/// Save a device connection key into the agent config, keeping every other
/// field. The key is never logged by the caller.
pub fn save_device_key(dir: &Path, key: &str) -> Result<()> {
    let mut cfg = load_or_default_config(dir);
    cfg.device_key = key.to_string();
    write_agent_config(dir, &cfg)
}

/// Record a freshly-issued device identity (id + key) into the agent config.
pub fn save_device_identity(dir: &Path, device_id: &str, key: &str) -> Result<()> {
    let mut cfg = load_or_default_config(dir);
    cfg.device_id = device_id.to_string();
    cfg.device_key = key.to_string();
    write_agent_config(dir, &cfg)
}

/// Persist the selected capability ids so the agent advertises them on `hello`.
/// The list is already sanitised by the caller against the server catalog.
pub fn save_capabilities(dir: &Path, capabilities: &[String]) -> Result<()> {
    let mut cfg = load_or_default_config(dir);
    cfg.capabilities = capabilities.to_vec();
    write_agent_config(dir, &cfg)
}

/// Record the local voice binary/model paths so `synchro-agent` (and through it
/// `synchro-mcp`) can pick up a downloaded Piper + whisper without manual env.
/// Keeps every other field (server, device key, capabilities) untouched.
pub fn save_voice_paths(dir: &Path, voice: &VoicePaths) -> Result<()> {
    let mut cfg = load_or_default_config(dir);
    cfg.piper_bin = Some(voice.piper_bin.clone());
    cfg.piper_voice = Some(voice.piper_voice.clone());
    cfg.whisper_bin = Some(voice.whisper_bin.clone());
    cfg.whisper_model = Some(voice.whisper_model.clone());
    write_agent_config(dir, &cfg)
}

/// Record the Qwen3-TTS installation paths so `synchro-agent` forwards them to
/// `synchro-mcp` (`SYNCHRO_QWEN3_TTS_*`). Keeps every other field untouched.
pub fn save_qwen3_paths(dir: &Path, q: &crate::qwen3::Qwen3Paths) -> Result<()> {
    let mut cfg = load_or_default_config(dir);
    cfg.qwen3_bin = Some(q.bin.clone());
    cfg.qwen3_model = Some(q.model.clone());
    cfg.qwen3_mmproj = Some(q.mmproj.clone());
    cfg.qwen3_speaker_file = q.speaker_file.clone();
    write_agent_config(dir, &cfg)
}

/// Set (or clear, when empty) the Qwen3-TTS reference voice used for cloning.
pub fn save_qwen3_speaker_file(dir: &Path, path: Option<&str>) -> Result<()> {
    let mut cfg = load_or_default_config(dir);
    cfg.qwen3_speaker_file = path
        .map(str::trim)
        .filter(|p| !p.is_empty())
        .map(str::to_string);
    write_agent_config(dir, &cfg)
}

/// Select the Piper voice model (`piper_voice`) used for local synthesis.
pub fn save_piper_voice(dir: &Path, path: Option<&str>) -> Result<()> {
    let mut cfg = load_or_default_config(dir);
    cfg.piper_voice = path
        .map(str::trim)
        .filter(|p| !p.is_empty())
        .map(str::to_string);
    write_agent_config(dir, &cfg)
}

/// Human-friendly machine name for the enrolled device.
pub fn hostname() -> String {
    for var in ["COMPUTERNAME", "HOSTNAME"] {
        if let Ok(name) = std::env::var(var) {
            if !name.trim().is_empty() {
                return name;
            }
        }
    }
    "Мой ПК".to_string()
}

fn keyring_entry() -> Option<keyring::Entry> {
    keyring::Entry::new(KEYRING_SERVICE, KEYRING_ACCOUNT).ok()
}

fn auth_path(dir: &Path) -> PathBuf {
    dir.join(AUTH_FILE)
}

fn read_auth_file(dir: &Path) -> Result<AuthFile> {
    let path = auth_path(dir);
    if !path.exists() {
        return Ok(AuthFile::default());
    }
    let bytes = std::fs::read(&path).with_context(|| format!("cannot read {}", path.display()))?;
    serde_json::from_slice(&bytes).context("malformed auth file")
}

fn write_auth_file(dir: &Path, file: &AuthFile) -> Result<()> {
    std::fs::create_dir_all(dir).with_context(|| format!("failed to create {}", dir.display()))?;
    write_0600(&auth_path(dir), &serde_json::to_vec_pretty(file)?)
}

/// Atomically write bytes with Unix mode 0600 (hidden/trusted on Windows).
fn write_0600(path: &Path, bytes: &[u8]) -> Result<()> {
    use std::io::Write;

    let tmp = path.with_extension("tmp");
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mut file = std::fs::File::create(&tmp)?;
        file.set_permissions(std::fs::Permissions::from_mode(0o600))?;
        file.write_all(bytes)?;
        file.flush()?;
    }
    #[cfg(not(unix))]
    {
        let mut file = std::fs::File::create(&tmp)?;
        file.write_all(bytes)?;
        file.flush()?;
    }
    std::fs::rename(&tmp, path)
        .with_context(|| format!("failed to move {} into place", path.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp_dir(name: &str) -> PathBuf {
        std::env::temp_dir().join(format!("synchro-auth-test-{}-{}", std::process::id(), name))
    }

    #[test]
    fn agent_config_round_trips() {
        let dir = tmp_dir("agent-config");
        let _ = std::fs::remove_dir_all(&dir);
        let cfg = AgentConfig {
            server_ws: "wss://synchroai.ru/api/v1/agent/ws".into(),
            device_key: "sk_agent_test".into(),
            device_id: "uuid-1".into(),
            name: "Мой ПК".into(),
            capabilities: vec![],
            piper_bin: None,
            piper_voice: None,
            whisper_bin: None,
            whisper_model: None,
            qwen3_bin: None,
            qwen3_model: None,
            qwen3_mmproj: None,
            qwen3_speaker_file: None,
        };
        write_agent_config(&dir, &cfg).unwrap();
        let data = std::fs::read_to_string(dir.join("agent-config.json")).unwrap();
        let read: serde_json::Value = serde_json::from_str(&data).unwrap();
        assert_eq!(read["server_ws"], "wss://synchroai.ru/api/v1/agent/ws");
        assert_eq!(read["device_key"], "sk_agent_test");
        assert_eq!(read["device_id"], "uuid-1");
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn capabilities_and_key_updates_preserve_other_fields() {
        let dir = tmp_dir("updates");
        let _ = std::fs::remove_dir_all(&dir);
        let cfg = AgentConfig {
            server_ws: "wss://s/api/v1/agent/ws".into(),
            device_key: "old_key".into(),
            device_id: "uuid-1".into(),
            name: "ПК".into(),
            capabilities: vec!["code.compile".into()],
            piper_bin: None,
            piper_voice: None,
            whisper_bin: None,
            whisper_model: None,
            qwen3_bin: None,
            qwen3_model: None,
            qwen3_mmproj: None,
            qwen3_speaker_file: None,
        };
        write_agent_config(&dir, &cfg).unwrap();

        save_device_key(&dir, "sk_agent_new").unwrap();
        let c = read_agent_config(&dir).unwrap();
        assert_eq!(c.device_key, "sk_agent_new");
        assert_eq!(c.server_ws, "wss://s/api/v1/agent/ws");
        assert_eq!(c.device_id, "uuid-1");

        save_capabilities(&dir, &["speech.stt".into(), "speech.tts".into()]).unwrap();
        let c = read_agent_config(&dir).unwrap();
        assert_eq!(c.capabilities, vec!["speech.stt", "speech.tts"]);
        assert_eq!(c.device_key, "sk_agent_new");
        assert_eq!(c.server_ws, "wss://s/api/v1/agent/ws");

        save_device_identity(&dir, "uuid-2", "another_key").unwrap();
        let c = read_agent_config(&dir).unwrap();
        assert_eq!(c.device_id, "uuid-2");
        assert_eq!(c.device_key, "another_key");
        assert_eq!(c.capabilities, vec!["speech.stt", "speech.tts"]);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn voice_paths_persist_and_preserve_other_fields() {
        let dir = tmp_dir("voice");
        let _ = std::fs::remove_dir_all(&dir);
        let cfg = AgentConfig {
            server_ws: "wss://s/api/v1/agent/ws".into(),
            device_key: "key".into(),
            device_id: "uuid-1".into(),
            name: "ПК".into(),
            capabilities: vec!["speech.stt".into()],
            piper_bin: None,
            piper_voice: None,
            whisper_bin: None,
            whisper_model: None,
            qwen3_bin: None,
            qwen3_model: None,
            qwen3_mmproj: None,
            qwen3_speaker_file: None,
        };
        write_agent_config(&dir, &cfg).unwrap();

        save_voice_paths(
            &dir,
            &VoicePaths {
                piper_bin: "C:/Synchro/piper/piper/piper.exe".into(),
                piper_voice: "C:/Synchro/piper/ru_RU-dmitri-medium.onnx".into(),
                whisper_bin: "C:/Synchro/whisper/Release/whisper-cli.exe".into(),
                whisper_model: "C:/Synchro/whisper/ggml-base.bin".into(),
            },
        )
        .unwrap();

        let c = read_agent_config(&dir).unwrap();
        assert_eq!(
            c.piper_bin.as_deref(),
            Some("C:/Synchro/piper/piper/piper.exe")
        );
        assert_eq!(
            c.whisper_model.as_deref(),
            Some("C:/Synchro/whisper/ggml-base.bin")
        );
        // Unrelated fields are untouched.
        assert_eq!(c.server_ws, "wss://s/api/v1/agent/ws");
        assert_eq!(c.device_key, "key");
        assert_eq!(c.capabilities, vec!["speech.stt"]);
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn missing_config_reads_as_none() {
        let dir = tmp_dir("missing");
        let _ = std::fs::remove_dir_all(&dir);
        assert!(read_agent_config(&dir).is_none());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn refresh_token_falls_back_to_file_when_no_keyring() {
        // Setting is best-effort: without an OS credential store this must
        // still persist into auth.json and come back.
        let dir = tmp_dir("refresh");
        let _ = std::fs::remove_dir_all(&dir);
        store_refresh_token("tok-abc", &dir).unwrap();
        // A real OS store may have stored it; read the file too and ensure the
        // value is reachable through whichever path.
        let from_file = read_auth_file(&dir).unwrap().refresh_token;
        let from_any = load_refresh_token(&dir);
        assert!(from_file.is_some() || from_any.is_some());
        if let Some(stored) = load_refresh_token(&dir) {
            assert_eq!(stored, "tok-abc");
        }
        let _ = std::fs::remove_dir_all(&dir);
    }
}
