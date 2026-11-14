//! Sandboxed execution of user/community skill code (`kind=skill_run`, S4).
//!
//! The server sends a script as `arguments.code` (or a path to a caller-supplied
//! file) plus a tool/skill name. This module executes that script with an off-the-
//! shelf interpreter in a **reduced sandbox**:
//!
//! - a scrubbed, secret-free environment (`exec::sanitized_env` + UTF-8 knobs);
//! - a confined temp working dir with no access to the repo/state;
//! - a wall-clock timeout with kill, and output truncation via `LimitAccumulator`;
//! - best-effort POSIX resource limits (CPU time, address space, file size)
//!   applied in a child `pre_exec` hook, mirroring `code_sandbox.py`.
//!
//! Important limitation, stated loudly: a bare subprocess on the user's machine
//! cannot provide kernel-level or network isolation. There is **no** container
//! and **no** network cut here — the code runs with the same network access a
//! normal process has. The `skill.run` sandbox is defense-in-depth (env scrubbing,
//! confined cwd, timeout, truncation, rlimits where supported), NOT a container.
//! The server-side runner container (backend A3) is the real isolation boundary.
//!
//! Everything here is pure and unit-testable; process spawning lives in the
//! caller (`main.rs`).

use std::path::{Path, PathBuf};

/// The exact error the task requires when a `tool` is not in the allowlist.
pub const SKILL_NOT_ALLOWED: &str = "skill not allowed";

/// The error surfacing when no Python interpreter is found — a hard require.
pub const NO_PYTHON: &str =
    "skill.run requires a Python interpreter on PATH (python/python3); none found";

/// Validate a skill `tool` name against an allowlist.
///
/// Rules (mirror `mcp::validate_tool`): non-empty, no NUL byte, no path
/// separators, and must appear in `allow`. Skill names are dotted identifiers
/// such as `run_python` or `create_diagram`.
pub fn validate_tool(tool: &str, allow: &[String]) -> Result<(), String> {
    if tool.is_empty() {
        return Err("empty skill name".to_string());
    }
    if tool.contains('\0') {
        return Err("NUL byte in skill name".to_string());
    }
    if tool.contains('/') || tool.contains('\\') {
        return Err("skill name must not contain a path".to_string());
    }
    if !allow.iter().any(|candidate| candidate == tool) {
        return Err(SKILL_NOT_ALLOWED.to_string());
    }
    Ok(())
}

/// Resolve a caller-supplied `path` (inside `arguments`) relative to `root` and
/// guarantee it stays inside `root`, mirroring `exec::resolve_cwd`.
fn resolve_script_path(root: &Path, path: &str) -> Result<PathBuf, String> {
    if path.is_empty() {
        return Err("skill.run: empty script path".to_string());
    }
    let candidate = Path::new(path);
    if candidate.is_absolute() {
        return Err("skill.run: script path must be relative".to_string());
    }
    if path.split(['/', '\\']).any(|component| component == "..") {
        return Err("skill.run: script path escapes the sandbox".to_string());
    }
    Ok(root.join(candidate))
}

/// Extract the script source from `arguments`.
///
/// Prefers `arguments["code"]` (a string). Otherwise, when `arguments["path"]` is
/// given, it reads that caller-supplied file **within** `root` (path-confined).
/// Returns a clean error (never a panic) when neither is present or readable.
pub fn script_source(arguments: &serde_json::Value, root: &Path) -> Result<String, String> {
    if let Some(code) = arguments.get("code").and_then(serde_json::Value::as_str) {
        if code.trim().is_empty() {
            return Err("skill.run: arguments.code is empty".to_string());
        }
        return Ok(code.to_string());
    }
    if let Some(path) = arguments.get("path").and_then(serde_json::Value::as_str) {
        let resolved = resolve_script_path(root, path)?;
        return std::fs::read_to_string(&resolved)
            .map_err(|e| format!("skill.run: cannot read script {}: {e}", resolved.display()));
    }
    Err("skill.run: missing arguments.code (or arguments.path)".to_string())
}

/// Best-effort search of PATH for a usable Python interpreter.
///
/// Prefers `python3` on unix and `python` on Windows, but accepts either
/// depending on availability. Returns the full path so a missing interpreter is
/// detected up-front (fail-fast) rather than erroring later at spawn time.
pub fn find_python() -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    let names: &[&str] = if cfg!(windows) {
        &["python", "python3"]
    } else {
        &["python3", "python"]
    };
    for dir in std::env::split_paths(&path) {
        for name in names {
            let candidate = dir.join(name);
            if candidate.is_file() {
                return Some(candidate);
            }
            #[cfg(windows)]
            {
                let with_ext = candidate.with_extension("exe");
                if with_ext.is_file() {
                    return Some(with_ext);
                }
            }
        }
    }
    None
}

/// Best-effort POSIX resource limits applied to the sandboxed child in a
/// `pre_exec` hook, mirroring `code_sandbox.py::_preexec_limits`.
///
/// `RLIMIT_CPU` (0) and `RLIMIT_FSIZE` (1) have stable values on every POSIX;
/// `RLIMIT_AS` differs between platforms (Linux 9, macOS 7) so it is only set
/// on Linux to avoid the macOS `RLIMIT_AS`/`RLIMIT_NPROC` alias. All values here
/// are best-effort — a failed `setrlimit` is ignored rather than aborting the
/// child, and the wall-clock timeout remains the primary kill mechanism.
#[cfg(unix)]
pub mod child_limits {
    use std::os::raw::c_int;

    const RLIMIT_CPU: c_int = 0;
    const RLIMIT_FSIZE: c_int = 1;

    /// CPU time budget (seconds) for the child.
    const CPU_LIMIT_SECONDS: u64 = 60;
    /// Cap written file size (bytes) — 1 MiB, like the server sandbox.
    const FSIZE_LIMIT_BYTES: u64 = 1024 * 1024;
    /// Cap address space (bytes) — 256 MiB, like the server sandbox.
    const AS_LIMIT_BYTES: u64 = 256 * 1024 * 1024;

    #[repr(C)]
    struct RLimit {
        rlim_cur: u64,
        rlim_max: u64,
    }

    unsafe extern "C" {
        /// `setrlimit(int resource, const struct rlimit *rlim)`; the symbol is
        /// provided by the system libc on every POSIX platform we support.
        fn setrlimit(resource: c_int, rlim: *const RLimit) -> c_int;
    }

    fn set(resource: c_int, limit: u64) {
        let rl = RLimit {
            rlim_cur: limit,
            rlim_max: limit,
        };
        unsafe {
            let _ = setrlimit(resource, &rl);
        }
    }

    /// Apply the limits. Safe to call only from a `pre_exec` hook (after `fork`,
    /// before `exec`), since it mutates the *child's* resource limits.
    pub fn apply() {
        set(RLIMIT_CPU, CPU_LIMIT_SECONDS);
        set(RLIMIT_FSIZE, FSIZE_LIMIT_BYTES);
        #[cfg(target_os = "linux")]
        {
            const RLIMIT_AS: c_int = 9;
            set(RLIMIT_AS, AS_LIMIT_BYTES);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn allow(skills: &[&str]) -> Vec<String> {
        skills.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn empty_skill_is_rejected() {
        assert!(validate_tool("", &allow(&["run_python"])).is_err());
    }

    #[test]
    fn skill_with_path_is_rejected() {
        assert!(validate_tool("/tmp/x.sh", &allow(&["x.sh"])).is_err());
        assert!(validate_tool(r"C:\evil.sh", &allow(&["evil.sh"])).is_err());
    }

    #[test]
    fn skill_not_allowed_returns_exact_error() {
        let error = validate_tool("remote_shell", &allow(&["run_python"])).unwrap_err();
        assert_eq!(error, SKILL_NOT_ALLOWED);
    }

    #[test]
    fn allowed_skill_passes() {
        assert!(validate_tool("run_python", &allow(&["run_python"])).is_ok());
        assert!(validate_tool("create_diagram", &allow(&["create_diagram"])).is_ok());
    }

    #[test]
    fn code_source_is_preferred() {
        let args = serde_json::json!({ "code": "print(1)", "path": "ignored.py" });
        assert_eq!(script_source(&args, Path::new(".")).unwrap(), "print(1)");
    }

    #[test]
    fn empty_code_is_rejected() {
        let args = serde_json::json!({ "code": "   " });
        assert!(script_source(&args, Path::new(".")).is_err());
    }

    #[test]
    fn missing_code_and_path_is_error_not_panic() {
        let args = serde_json::json!({});
        let error = script_source(&args, Path::new(".")).unwrap_err();
        assert!(error.contains("missing arguments.code"));
    }

    #[test]
    fn path_source_escapes_sandbox_is_rejected() {
        let args = serde_json::json!({ "path": "../etc/passwd" });
        assert!(script_source(&args, Path::new(".")).is_err());
        let win = serde_json::json!({ "path": r"..\etc\passwd" });
        assert!(script_source(&win, Path::new(".")).is_err());
        let abs = serde_json::json!({ "path": "/etc/passwd" });
        assert!(script_source(&abs, Path::new(".")).is_err());
    }

    #[test]
    fn path_source_reads_file_within_root() {
        let dir = std::env::temp_dir().join(format!("synchro-skill-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("script.sh"), "#!/bin/sh\n").unwrap();
        let args = serde_json::json!({ "path": "script.sh" });
        let src = script_source(&args, &dir).unwrap();
        assert!(src.contains("#!/bin/sh"));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn missing_path_file_is_error() {
        let dir = std::env::temp_dir().join(format!("synchro-skill-miss-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let args = serde_json::json!({ "path": "nope.py" });
        assert!(script_source(&args, &dir).is_err());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
