//! Minimal blocking HTTP client for the Synchro REST API.
//!
//! The desktop window runs inside Slint's synchronous event loop, so every call
//! here uses `reqwest::blocking`. Callers should run these on a background
//! thread and hand the result back to the UI via
//! `slint::invoke_from_event_loop` so the UI thread is never blocked.
//!
//! TLS is Rustls (no OpenSSL), configured through the `rustls-tls` feature.
//! Secrets (tokens, keys) are only used here and never logged.

use std::fmt;

use serde::Deserialize;
use serde_json::json;

/// A server-side registered device.
#[derive(Clone, Debug, Deserialize)]
pub struct Device {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub last_used_at: Option<String>,
}

/// A platform capability from the server catalog (`GET /capabilities`).
/// Only the fields the UI shows are modelled; `executors`/`hint` are ignored.
#[derive(Clone, Debug, Deserialize)]
pub struct Capability {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub available: bool,
}

/// Successful auth response with a pair of tokens.
#[derive(Clone, Debug)]
pub struct LoginResult {
    pub access_token: String,
    pub refresh_token: String,
}

/// Error surfaced from the API. `Unauthorized` lets callers trigger a refresh.
#[derive(Debug)]
pub enum ApiError {
    /// 401 — credentials/token rejected (unusable without a refresh).
    Unauthorized,
    /// Any other failure; `0` is the printable message.
    Other(String),
}

impl fmt::Display for ApiError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            ApiError::Unauthorized => write!(f, "не авторизован"),
            ApiError::Other(msg) => write!(f, "{msg}"),
        }
    }
}

impl std::error::Error for ApiError {}

/// Blocking client bound to one API origin (e.g. `https://synchroai.ru`).
pub struct Api {
    base: String,
}

impl Api {
    /// `base_url` may carry a trailing slash; it is normalised away and the
    /// REST prefix `/api/v1` is appended (unless already present), so callers
    /// pass the plain origin like `https://synchroai.ru`.
    pub fn new(base_url: &str) -> Self {
        let mut base = base_url.trim_end_matches('/').to_string();
        if !base.ends_with("/api/v1") {
            base.push_str("/api/v1");
        }
        Self { base }
    }

    fn url(&self, path: &str) -> String {
        format!("{}{}", self.base, path)
    }

    fn client() -> reqwest::blocking::Client {
        reqwest::blocking::Client::builder()
            .timeout(std::time::Duration::from_secs(15))
            .build()
            .expect("failed to build reqwest client")
    }

    /// `POST /auth/login` — exchange email/password for tokens.
    pub fn login(&self, email: &str, password: &str) -> Result<LoginResult, ApiError> {
        let resp = Self::client()
            .post(self.url("/auth/login"))
            .json(&json!({ "email": email, "password": password }))
            .send()
            .map_err(|e| ApiError::Other(format!("не удалось связаться с сервером: {e}")))?;
        finish_tokens(resp, "вход не выполнен")
    }

    /// `POST /auth/refresh` — exchange a refresh token for a fresh pair.
    ///
    /// The refresh endpoint returns a *flat* `TokenPairRead`, not a
    /// `{tokens: ...}` wrapper, unlike `/auth/login`.
    pub fn refresh(&self, refresh_token: &str) -> Result<LoginResult, ApiError> {
        let resp = Self::client()
            .post(self.url("/auth/refresh"))
            .json(&json!({ "refresh_token": refresh_token }))
            .send()
            .map_err(|e| ApiError::Other(format!("не удалось обновить сессию: {e}")))?;
        let status = resp.status();
        if status.as_u16() == 401 {
            return Err(ApiError::Unauthorized);
        }
        if !status.is_success() {
            return Err(ApiError::Other(format!(
                "сессия истекла, войдите заново: {}",
                error_text(resp)
            )));
        }
        let body: TokenPair = resp
            .json()
            .map_err(|e| ApiError::Other(format!("неверный ответ сервера: {e}")))?;
        Ok(LoginResult {
            access_token: body.access_token,
            refresh_token: body.refresh_token,
        })
    }

    /// `POST /devices` — enroll a new device; returns the device and its key.
    pub fn enroll_device(
        &self,
        access_token: &str,
        name: &str,
    ) -> Result<(Device, String), ApiError> {
        let resp = Self::client()
            .post(self.url("/devices"))
            .bearer_auth(access_token)
            .json(&json!({ "name": name }))
            .send()
            .map_err(|e| ApiError::Other(format!("не удалось зарегистрировать устройство: {e}")))?;
        if resp.status().as_u16() == 401 {
            return Err(ApiError::Unauthorized);
        }
        if !resp.status().is_success() {
            return Err(ApiError::Other(error_text(resp)));
        }
        let body: DeviceCreated = resp
            .json()
            .map_err(|e| ApiError::Other(format!("неверный ответ сервера: {e}")))?;
        Ok((body.device, body.key))
    }

    /// `GET /devices` — list every device of the current account.
    pub fn list_devices(&self, access_token: &str) -> Result<Vec<Device>, ApiError> {
        let resp = Self::client()
            .get(self.url("/devices"))
            .bearer_auth(access_token)
            .send()
            .map_err(|e| ApiError::Other(format!("не удалось получить устройства: {e}")))?;
        guard(resp.status())?;
        let body: DeviceList = resp
            .json()
            .map_err(|e| ApiError::Other(format!("неверный ответ сервера: {e}")))?;
        Ok(body.items)
    }

    /// `GET /capabilities` — the platform capability catalog for this account.
    pub fn list_capabilities(&self, access_token: &str) -> Result<Vec<Capability>, ApiError> {
        let resp = Self::client()
            .get(self.url("/capabilities"))
            .bearer_auth(access_token)
            .send()
            .map_err(|e| ApiError::Other(format!("не удалось получить возможности: {e}")))?;
        guard(resp.status())?;
        let body: CapabilityList = resp
            .json()
            .map_err(|e| ApiError::Other(format!("неверный ответ сервера: {e}")))?;
        Ok(body.items)
    }

    /// `DELETE /devices/{id}` — revoke a device.
    pub fn revoke_device(&self, access_token: &str, id: &str) -> Result<(), ApiError> {
        let resp = Self::client()
            .delete(self.url(&format!("/devices/{id}")))
            .bearer_auth(access_token)
            .send()
            .map_err(|e| ApiError::Other(format!("не удалось отключить устройство: {e}")))?;
        guard(resp.status())?;
        Ok(())
    }
}

#[derive(Deserialize)]
struct LoginResponse {
    tokens: TokenPair,
}

#[derive(Deserialize)]
struct TokenPair {
    access_token: String,
    refresh_token: String,
}

#[derive(Deserialize)]
struct DeviceCreated {
    device: Device,
    key: String,
}

#[derive(Deserialize)]
struct DeviceList {
    items: Vec<Device>,
}

#[derive(Deserialize)]
struct CapabilityList {
    items: Vec<Capability>,
}

/// Turn an auth-shaped response into `LoginResult`, mapping 401/5xx cleanly.
fn finish_tokens(
    resp: reqwest::blocking::Response,
    other_msg: &str,
) -> Result<LoginResult, ApiError> {
    let status = resp.status();
    if status.as_u16() == 401 {
        return Err(ApiError::Unauthorized);
    }
    if !status.is_success() {
        return Err(ApiError::Other(format!(
            "{other_msg}: {}",
            error_text(resp)
        )));
    }
    let body: LoginResponse = resp
        .json()
        .map_err(|e| ApiError::Other(format!("неверный ответ сервера: {e}")))?;
    Ok(LoginResult {
        access_token: body.tokens.access_token,
        refresh_token: body.tokens.refresh_token,
    })
}

/// Map a non-success status into an `ApiError` (401 keeps its own variant).
fn guard(status: reqwest::StatusCode) -> Result<(), ApiError> {
    if status.as_u16() == 401 {
        return Err(ApiError::Unauthorized);
    }
    if status.is_success() {
        return Ok(());
    }
    Err(ApiError::Other(format!("сервер вернул ошибку ({status})")))
}

/// Best-effort readable description from an error response (consumes it).
fn error_text(resp: reqwest::blocking::Response) -> String {
    let status = resp.status().to_string();
    let text = resp.text().unwrap_or_default().trim().to_string();
    if text.is_empty() {
        return status;
    }
    if let Ok(value) = serde_json::from_str::<serde_json::Value>(&text) {
        if let Some(detail) = value.get("detail").and_then(serde_json::Value::as_str) {
            return detail.to_string();
        }
    }
    text
}
