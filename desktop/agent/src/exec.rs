//! Safe execution primitives for the Synchro agent (Step 3, Э2).
//!
//! Everything here is intentionally pure and unit-testable so the risky
//! decisions (command allowlist, working-directory confinement, timeouts and
//! output truncation) can be verified without spawning processes or a socket.

use std::path::{Path, PathBuf};

/// The exact error the protocol requires when `argv[0]` is not in the allowlist.
pub const COMMAND_NOT_ALLOWED: &str = "command not allowed";

/// Validate a parsed `argv` against the command allowlist.
///
/// Rules:
/// - `argv` must be non-empty;
/// - `argv[0]` must be a bare program name: no `/`, no `\`;
/// - no argument may contain a NUL byte;
/// - `argv[0]` must appear in `allow`.
pub fn validate_argv(argv: &[String], allow: &[String]) -> Result<(), String> {
    let Some(program) = argv.first() else {
        return Err("empty argv".to_string());
    };
    if argv.iter().any(|arg| arg.contains('\0')) {
        return Err("NUL byte in argv".to_string());
    }
    if program.is_empty() {
        return Err("empty program name".to_string());
    }
    if program.contains('/') || program.contains('\\') {
        return Err("argv[0] must be a bare program name (no path)".to_string());
    }
    if !allow.iter().any(|candidate| candidate == program) {
        return Err(COMMAND_NOT_ALLOWED.to_string());
    }
    Ok(())
}

/// Resolve a relative `cwd` against `root` and guarantee it stays inside `root`.
///
/// Returns the canonicalized working directory. `None`/empty means the root
/// itself. Absolute paths and any `..` component are rejected.
pub fn resolve_cwd(root: &Path, cwd: Option<&str>) -> Result<PathBuf, String> {
    let root = std::fs::canonicalize(root).map_err(|e| format!("root unavailable: {e}"))?;

    let rel = match cwd {
        None | Some("") => return Ok(root),
        Some(rel) => rel,
    };

    let rel_path = Path::new(rel);
    if rel_path.is_absolute() {
        return Err("cwd must be relative".to_string());
    }
    if rel.split(['/', '\\']).any(|component| component == "..") {
        return Err("cwd escapes root".to_string());
    }

    let candidate = root.join(rel_path);
    let resolved = std::fs::canonicalize(&candidate).map_err(|e| format!("cwd not found: {e}"))?;
    if !resolved.starts_with(&root) {
        return Err("cwd escapes root".to_string());
    }
    Ok(resolved)
}

/// Clamp a requested timeout (seconds) to the allowed `1..=600` range.
pub fn clamp_timeout(seconds: i64) -> u64 {
    seconds.clamp(1, 600) as u64
}

/// The minimal, secret-free environment for a spawned task.
///
/// Only `PATH`, `HOME`/`USERPROFILE` and `LANG` are carried over; nothing else
/// (no secrets, tokens or application state) leaks into task processes.
pub fn sanitized_env() -> Vec<(String, String)> {
    let mut env: Vec<(String, String)> = Vec::new();

    if let Some(path) = std::env::var_os("PATH") {
        env.push(("PATH".to_string(), path.to_string_lossy().into_owned()));
    }
    for var in ["HOME", "USERPROFILE"] {
        if let Some(value) = std::env::var_os(var) {
            env.push((var.to_string(), value.to_string_lossy().into_owned()));
        }
    }
    if let Some(lang) = std::env::var_os("LANG") {
        env.push(("LANG".to_string(), lang.to_string_lossy().into_owned()));
    }

    env
}

/// Accumulates captured output up to a byte limit and reports truncation.
///
/// `take` returns how many bytes may be forwarded this call (never more than
/// `len`). Once the limit is reached, later calls return `0` and `truncated()`
/// becomes `true`.
#[derive(Debug)]
pub struct LimitAccumulator {
    limit: usize,
    taken: usize,
    truncated: bool,
}

impl LimitAccumulator {
    pub fn new(limit: usize) -> Self {
        Self {
            limit,
            taken: 0,
            truncated: false,
        }
    }

    /// Reserve `len` bytes against the limit; returns how many are allowed.
    pub fn take(&mut self, len: usize) -> usize {
        if self.truncated {
            return 0;
        }
        let available = self.limit.saturating_sub(self.taken);
        if available == 0 {
            self.truncated = true;
            return 0;
        }
        let take = len.min(available);
        self.taken += take;
        if take < len {
            self.truncated = true;
        }
        take
    }

    pub fn truncated(&self) -> bool {
        self.truncated
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_argv_is_rejected() {
        assert_eq!(
            validate_argv(&[], &["git".to_string()]),
            Err("empty argv".to_string())
        );
    }

    #[test]
    fn program_with_path_is_rejected() {
        let err = validate_argv(&["/usr/bin/git".to_string()], &["git".to_string()]);
        assert!(err.is_err());
        let win = validate_argv(&[r"C:\bin\git.exe".to_string()], &["git.exe".to_string()]);
        assert!(win.is_err());
    }

    #[test]
    fn program_not_in_allowlist_is_rejected() {
        let err = validate_argv(&["bash".to_string()], &["git".to_string()]).unwrap_err();
        assert_eq!(err, COMMAND_NOT_ALLOWED);
    }

    #[test]
    fn nul_byte_is_rejected_even_if_allowlisted() {
        let err = validate_argv(&["git\u{0}".to_string()], &["git\u{0}".to_string()]).unwrap_err();
        assert!(err.contains("NUL"));
    }

    #[test]
    fn valid_allowlisted_command_passes() {
        assert!(validate_argv(
            &["git".to_string(), "status".to_string()],
            &["git".to_string()],
        )
        .is_ok());
    }

    fn temp_root() -> PathBuf {
        let dir = std::env::temp_dir().join(format!("synchro-exec-test-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        dir
    }

    #[test]
    fn cwd_none_resolves_to_root() {
        let root = temp_root();
        let resolved = resolve_cwd(&root, None).unwrap();
        assert_eq!(resolved, std::fs::canonicalize(&root).unwrap());
    }

    #[test]
    fn cwd_absolute_is_rejected() {
        let root = temp_root();
        assert!(resolve_cwd(&root, Some("/etc")).is_err());
    }

    #[test]
    fn cwd_with_dotdot_is_rejected() {
        let root = temp_root();
        assert!(resolve_cwd(&root, Some("../escape")).is_err());
        // Windows-style separators too.
        assert!(resolve_cwd(&root, Some(r"..\escape")).is_err());
    }

    #[test]
    fn valid_relative_cwd_stays_inside_root() {
        let root = temp_root();
        let inner = root.join("sub");
        std::fs::create_dir_all(&inner).unwrap();
        let resolved = resolve_cwd(&root, Some("sub")).unwrap();
        assert!(resolved.starts_with(std::fs::canonicalize(&root).unwrap()));
    }

    #[test]
    fn missing_cwd_is_an_error() {
        let root = temp_root();
        assert!(resolve_cwd(&root, Some("nope")).is_err());
    }

    #[test]
    fn timeout_is_clamped() {
        assert_eq!(clamp_timeout(0), 1);
        assert_eq!(clamp_timeout(-5), 1);
        assert_eq!(clamp_timeout(30), 30);
        assert_eq!(clamp_timeout(99_999), 600);
    }

    #[test]
    fn sanitized_env_only_keeps_known_vars() {
        let env = sanitized_env();
        let names: Vec<&str> = env.iter().map(|(k, _)| k.as_str()).collect();
        assert!(names.contains(&"PATH"));
        for name in names {
            assert!(["PATH", "HOME", "USERPROFILE", "LANG"].contains(&name));
        }
    }

    #[test]
    fn output_is_truncated_at_limit() {
        let mut acc = LimitAccumulator::new(10);
        assert_eq!(acc.take(5), 5);
        assert!(!acc.truncated());
        assert_eq!(acc.take(5), 5);
        assert!(!acc.truncated());
        assert_eq!(acc.take(5), 0);
        assert!(acc.truncated());
        // Even zero-length take after truncation stays 0.
        assert_eq!(acc.take(1), 0);
    }

    #[test]
    fn partial_chunk_fills_limit() {
        let mut acc = LimitAccumulator::new(10);
        assert_eq!(acc.take(12), 10);
        assert!(acc.truncated());
    }
}
