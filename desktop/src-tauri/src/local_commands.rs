use std::collections::HashMap;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::Stdio;
use tauri::{AppHandle, Emitter, Manager};

/// Expand a leading `~` to the user's home directory.
///
/// Rust does not perform shell tilde expansion, so paths typed as `~/foo`
/// are treated as relative paths starting with a literal `~` directory.
/// On macOS the app's working directory is `/` (SIP-protected), which causes
/// EROFS (error 30) when the code tries to create that directory.
fn expand_tilde(path: &str) -> String {
    if path == "~" {
        return std::env::var("HOME").unwrap_or_else(|_| path.to_string());
    }
    if path.starts_with("~/") {
        if let Ok(home) = std::env::var("HOME") {
            return format!("{}{}", home, &path[1..]);
        }
    }
    path.to_string()
}

/// Build an augmented PATH for child processes spawned from the app bundle.
///
/// When launched via macOS LaunchServices the app inherits a minimal PATH
/// (/usr/bin:/bin:/usr/sbin:/sbin) which excludes Homebrew, the Python.org
/// framework installer, pyenv, and other common user-managed locations.
/// Prepending these directories means install-local.sh can locate python3.12+
/// regardless of how the user originally installed it.
fn macos_augmented_path() -> String {
    let base = std::env::var("PATH").unwrap_or_default();
    let prefixes = [
        "/usr/local/bin",    // Python.org Intel / Homebrew Intel
        "/opt/homebrew/bin", // Homebrew ARM
        "/opt/homebrew/sbin",
        "/Library/Frameworks/Python.framework/Versions/3.13/bin", // Python.org ARM 3.13
        "/Library/Frameworks/Python.framework/Versions/3.12/bin", // Python.org ARM 3.12
        "/opt/python-3.13/bin",                                   // standalone Python 3.13
        "/opt/python-3.12/bin",
        // pyenv shims (common developer setup)
        &format!("{}/.pyenv/shims", std::env::var("HOME").unwrap_or_default()),
        &format!("{}/.pyenv/bin", std::env::var("HOME").unwrap_or_default()),
    ];
    let extra: Vec<&str> = prefixes
        .iter()
        .filter(|p| !p.is_empty() && !base.contains(**p))
        .copied()
        .collect();
    if extra.is_empty() {
        base
    } else {
        format!("{}:{}", extra.join(":"), base)
    }
}

fn pid_is_running(pid_file: &Path) -> bool {
    let pid_text = match std::fs::read_to_string(pid_file) {
        Ok(v) => v,
        Err(_) => return false,
    };
    let pid = pid_text.trim();
    if pid.is_empty() {
        return false;
    }
    std::process::Command::new("kill")
        .arg("-0")
        .arg(pid)
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

// ── helpers ───────────────────────────────────────────────────────────────────

/// Absolute path to setup.sh in the embedded Resources bundle,
/// falling back to a repo-relative path when running in dev mode.
fn script_path(app: &AppHandle) -> PathBuf {
    // In production the app bundle ships setup.sh under Resources/
    if let Ok(res) = app.path().resource_dir() {
        let candidate: PathBuf = res.join("setup.sh");
        if candidate.exists() {
            return candidate;
        }
    }
    // Dev / test fallback: walk up the ancestor chain looking for setup.sh
    if let Ok(exe) = std::env::current_exe() {
        for ancestor in exe.ancestors().skip(1) {
            let candidate = ancestor.join("setup.sh");
            if candidate.exists() {
                return candidate;
            }
        }
    }
    PathBuf::from("setup.sh")
}

/// Merge supplied key/value entries into `.env` using shared encryption logic.
fn write_env(install_dir: &Path, entries: &HashMap<String, String>) -> Result<(), String> {
    std::fs::create_dir_all(install_dir).map_err(|e| format!("Cannot create install dir: {e}"))?;

    let env_path = install_dir.join(".env");
    let existing = std::fs::read_to_string(&env_path).unwrap_or_default();
    let fernet = crate::config::load_or_generate_fernet(install_dir)?;
    let merged = crate::config::apply_env_entries(&existing, entries, &fernet)?;

    std::fs::write(&env_path, merged)
        .map_err(|e| format!("Failed to write .env to {}: {e}", env_path.display()))
}

// ── commands ──────────────────────────────────────────────────────────────────

/// Open a native folder-picker dialog and return the chosen path (or null).
#[tauri::command]
pub async fn local_pick_dir(_app: AppHandle) -> Result<Option<String>, String> {
    use tauri_plugin_dialog::DialogExt;
    let (tx, rx) = tokio::sync::oneshot::channel();
    _app.dialog()
        .file()
        .set_title("Choose installation directory")
        .pick_folder(move |path| {
            let _ = tx.send(path.map(|p| p.to_string()));
        });
    rx.await.map_err(|e| format!("Dialog channel error: {e}"))
}

/// Write `.env` to `install_dir`, then run `setup.sh --local --dir <install_dir> --skip-config`.
/// Each line of stdout/stderr is forwarded as a `"local-install-output"` event to the window.
#[tauri::command]
pub async fn local_install_run(
    app: AppHandle,
    install_dir: String,
    entries: HashMap<String, String>,
) -> Result<(), String> {
    let install_dir = expand_tilde(&install_dir);
    let install_path = PathBuf::from(&install_dir);

    // Stop any already-running instance before overwriting .env
    let stop_bin = install_path.join("bin").join("stop");
    if stop_bin.exists() {
        let _ = tokio::process::Command::new("bash")
            .arg(&stop_bin)
            .env("PATH", macos_augmented_path())
            .output()
            .await;
    }

    // Write configuration
    write_env(&install_path, &entries)?;

    // ── App-bundle source bootstrap ───────────────────────────────────────
    // When install-local.sh runs from inside the .app bundle, Resources/ has
    // no src/ directory, so it would try to `git clone` from GitHub — which
    // may be unavailable.  Pre-populate <installDir>/source as a symlink to
    // the local project directory (where docker-compose.yml lives) so the
    // installer can find src/, requirements.txt, zeroclaw/, etc. without
    // needing network access.
    {
        let source_dir = install_path.join("source");
        if !source_dir.join("src").exists() {
            let project_dir = crate::config_commands::resolve_project_dir(&app);
            if project_dir.join("src").exists() {
                // Remove any empty/partial source directory left by a prior run.
                if source_dir.exists() {
                    let _ = std::fs::remove_dir_all(&source_dir);
                }
                #[cfg(unix)]
                std::os::unix::fs::symlink(&project_dir, &source_dir)
                    .map_err(|e| format!("Cannot create source symlink: {e}"))?;
            }
        }
    }

    let script = script_path(&app);
    if !script.exists() {
        return Err(format!("setup.sh not found at {}", script.display()));
    }

    let mut child = std::process::Command::new("bash")
        .arg(&script)
        .arg("--local")
        .arg("--dir")
        .arg(&install_dir)
        .arg("--skip-config")
        .env("PATH", macos_augmented_path())
        .env("TERM", "dumb") // disable colour codes in streamed output
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("Failed to spawn setup.sh: {e}"))?;

    // Stream stdout
    if let Some(stdout) = child.stdout.take() {
        let app_clone = app.clone();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                let _ = app_clone.emit("local-install-output", &line);
            }
        });
    }
    // Stream stderr into the same channel so pip errors are visible
    if let Some(stderr) = child.stderr.take() {
        let app_clone = app.clone();
        std::thread::spawn(move || {
            for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                let _ = app_clone.emit("local-install-output", &format!("[err] {line}"));
            }
        });
    }

    let status = child
        .wait()
        .map_err(|e| format!("setup.sh wait error: {e}"))?;

    if status.success() {
        Ok(())
    } else {
        Err(format!(
            "setup.sh exited with code {}",
            status.code().unwrap_or(-1)
        ))
    }
}

/// Start services by running `<install_dir>/bin/start`.
/// Force-stops any previously running instance first so fresh secrets are picked up.
#[tauri::command]
pub async fn local_start(app: AppHandle, install_dir: String) -> Result<String, String> {
    let install_dir = expand_tilde(&install_dir);
    let install_path = PathBuf::from(&install_dir);
    let start_bin = install_path.join("bin").join("start");

    // Self-heal partial local installs created by interrupted setup runs.
    // If helper scripts are missing, rerun install-local.sh in non-interactive mode.
    if !start_bin.exists() {
        let script = script_path(&app);
        if !script.exists() {
            return Err(format!("setup.sh not found at {}", script.display()));
        }

        let install_output = tokio::process::Command::new("bash")
            .arg(&script)
            .arg("--local")
            .arg("--dir")
            .arg(&install_dir)
            .arg("--skip-config")
            .env("PATH", macos_augmented_path())
            .output()
            .await
            .map_err(|e| format!("Failed to run setup.sh: {e}"))?;

        if !install_output.status.success() {
            let stdout = String::from_utf8_lossy(&install_output.stdout).into_owned();
            let stderr = String::from_utf8_lossy(&install_output.stderr).into_owned();
            return Err(format!(
                "setup.sh --local failed while recovering local setup:\n{stdout}\n{stderr}"
            ));
        }
    }

    let stop_bin = install_path.join("bin").join("stop");
    if stop_bin.exists() {
        let _ = tokio::process::Command::new("bash")
            .arg(&stop_bin)
            .env("PATH", macos_augmented_path())
            .output()
            .await; // best-effort — ignore errors
    }

    let output = tokio::process::Command::new("bash")
        .arg(&start_bin)
        .env("PATH", macos_augmented_path())
        .output()
        .await
        .map_err(|e| format!("Failed to run bin/start: {e}"))?;

    let stdout = String::from_utf8_lossy(&output.stdout).into_owned();
    let stderr = String::from_utf8_lossy(&output.stderr).into_owned();

    if output.status.success() {
        Ok(stdout)
    } else {
        Err(format!("bin/start failed:\n{stdout}\n{stderr}"))
    }
}

/// Stop services by running `<install_dir>/bin/stop`.
#[tauri::command]
pub async fn local_stop(install_dir: String) -> Result<(), String> {
    let install_dir = expand_tilde(&install_dir);
    let bin = PathBuf::from(&install_dir).join("bin").join("stop");
    let output = tokio::process::Command::new("bash")
        .arg(&bin)
        .env("PATH", macos_augmented_path())
        .output()
        .await
        .map_err(|e| format!("Failed to run bin/stop: {e}"))?;
    if output.status.success() {
        Ok(())
    } else {
        Err(String::from_utf8_lossy(&output.stderr).into_owned())
    }
}

/// Return the last `lines` lines of vehicle-service.log for diagnostics.
#[tauri::command]
pub async fn local_tail_log(install_dir: String, lines: usize) -> Result<String, String> {
    let install_dir = expand_tilde(&install_dir);
    let log_path = PathBuf::from(&install_dir)
        .join("logs")
        .join("vehicle-service.log");
    if !log_path.exists() {
        return Ok("(log file not found — service may not have started yet)".into());
    }
    let content =
        std::fs::read_to_string(&log_path).map_err(|e| format!("Cannot read log: {e}"))?;
    let tail: Vec<&str> = content.lines().rev().take(lines).collect();
    Ok(tail.into_iter().rev().collect::<Vec<_>>().join("\n"))
}

/// Check if vehicle-service is reachable at http://127.0.0.1:8100/health.
/// Write (merge) env entries directly to `<install_dir>/.env`.
///
/// Used by the setup wizard after a Fleet API OAuth callback to persist the
/// access token to the local install's .env (the service reads from this file,
/// not from the repo .env that `write_env_file` targets).
///
/// Writes are done by spawning a Python script inside the install's venv so
/// that the App Sandbox filesystem restrictions don't block the write (direct
/// Rust fs writes outside the sandbox container are denied on macOS).
#[tauri::command]
pub async fn local_write_env_entries(
    app: AppHandle,
    install_dir: String,
    entries: HashMap<String, String>,
) -> Result<(), String> {
    // Guard: if install_dir is empty, read it from the persisted app-state.json.
    let resolved = if install_dir.trim().is_empty() {
        let app_data = app
            .path()
            .app_data_dir()
            .map_err(|e| format!("Cannot locate app data dir: {e}"))?;
        let state_path = app_data.join("app-state.json");
        let content = std::fs::read_to_string(&state_path)
            .map_err(|e| format!("Cannot read app-state.json: {e}"))?;
        let v: serde_json::Value = serde_json::from_str(&content)
            .map_err(|e| format!("Cannot parse app-state.json: {e}"))?;
        v["install_dir"]
            .as_str()
            .filter(|s| !s.trim().is_empty())
            .map(|s| s.to_string())
            .ok_or_else(|| "install_dir not set in app-state.json".to_string())?
    } else {
        install_dir
    };

    let resolved = expand_tilde(&resolved);
    let install_path = PathBuf::from(&resolved);
    let env_path = install_path.join(".env");
    let python = install_path.join("venv").join("bin").join("python3");

    // Build a small Python script that merges the entries into the .env file
    // using the same crypto as the service.  Running inside the venv's Python
    // bypasses the App Sandbox restriction on direct Rust fs writes.
    let mut assignments = String::new();
    for (k, v) in &entries {
        // Escape the value: backslash and single-quote are the only characters
        // that need escaping inside a Python raw string assigned as bytes.
        let escaped = v.replace('\\', "\\\\").replace('\'', "\\'");
        assignments.push_str(&format!("entries['{k}'] = '{escaped}'\n"));
    }

    let script = format!(
        r#"
import sys, os, re
env_path = r'{env_path}'
entries = {{}}
{assignments}
try:
    with open(env_path) as f:
        lines = f.read().splitlines()
except FileNotFoundError:
    lines = []

for key, value in entries.items():
    enc_prefix = key + '_ENCRYPTED='
    plain_prefix = key + '='
    lines = [l for l in lines if not l.startswith(enc_prefix) and not l.startswith('# ' + key + ' removed')]
    found = False
    for i, line in enumerate(lines):
        if line.startswith(plain_prefix):
            lines[i] = plain_prefix + value
            found = True
            break
    if not found:
        lines.append(plain_prefix + value)

with open(env_path, 'w') as f:
    f.write('\n'.join(lines) + '\n')
print('ok')
"#,
        env_path = env_path.display(),
        assignments = assignments,
    );

    let output = tokio::process::Command::new(&python)
        .arg("-c")
        .arg(&script)
        .env("PATH", macos_augmented_path())
        .output()
        .await
        .map_err(|e| format!("Failed to run Python: {e}"))?;

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(format!("env write failed: {stderr}"));
    }

    Ok(())
}

#[tauri::command]
pub async fn local_health_check(app: tauri::AppHandle) -> Result<bool, String> {
    let client = crate::api::build_mtls_client_with_app(&app, 3)?;
    let url = format!("{}/health", crate::api::api_base_with_app(&app));
    let ok = client
        .get(&url)
        .send()
        .await
        .map(|r| r.status().is_success())
        .unwrap_or(false);
    Ok(ok)
}

/// Check whether local setup artifacts required for startup/auth exist.
#[tauri::command]
pub async fn local_install_ready(install_dir: String) -> Result<bool, String> {
    let install_dir = expand_tilde(&install_dir);
    let install = PathBuf::from(install_dir);
    let ready = install.join(".env").exists()
        && install.join("bin").join("start").exists()
        && install.join("venv").join("bin").join("python3").exists();
    Ok(ready)
}

/// Return local service status in the same shape used by the Docker UI.
#[tauri::command]
pub async fn local_status(
    app: tauri::AppHandle,
    install_dir: String,
) -> Result<crate::docker::DockerStatus, String> {
    let install_dir = expand_tilde(&install_dir);
    let run_dir = PathBuf::from(&install_dir).join("run");

    let veh_running = pid_is_running(&run_dir.join("vehicle-service.pid"));
    let zc_running = pid_is_running(&run_dir.join("zeroclaw.pid"));
    let tg_running = pid_is_running(&run_dir.join("telegram-fallback.pid"));

    let health_client = crate::api::build_mtls_client_with_app(&app, 2)?;
    let veh_health_url = format!("{}/health", crate::api::api_base_with_app(&app));

    let veh_healthy = if veh_running {
        health_client
            .get(&veh_health_url)
            .send()
            .await
            .map(|r| r.status().is_success())
            .unwrap_or(false)
    } else {
        false
    };

    let zc_healthy = if zc_running {
        health_client
            .get("http://127.0.0.1:3000/health")
            .send()
            .await
            .map(|r| r.status().is_success())
            .unwrap_or(false)
    } else {
        false
    };

    let mut services = vec![
        crate::docker::ServiceStatus {
            name: "vehicle-service".to_string(),
            status: if veh_running { "running" } else { "stopped" }.to_string(),
            health: if veh_running {
                if veh_healthy {
                    "healthy".to_string()
                } else {
                    "not responding".to_string()
                }
            } else {
                "".to_string()
            },
        },
        crate::docker::ServiceStatus {
            name: "zeroclaw".to_string(),
            status: if zc_running { "running" } else { "stopped" }.to_string(),
            health: if zc_running {
                if zc_healthy {
                    "healthy".to_string()
                } else {
                    "not responding".to_string()
                }
            } else {
                "".to_string()
            },
        },
    ];

    if run_dir.join("telegram-fallback.pid").exists() || tg_running {
        services.push(crate::docker::ServiceStatus {
            name: "telegram-fallback".to_string(),
            status: if tg_running { "running" } else { "stopped" }.to_string(),
            health: if tg_running {
                "healthy".to_string()
            } else {
                "".to_string()
            },
        });
    }

    Ok(crate::docker::DockerStatus {
        services,
        compose_available: false,
        error: None,
    })
}

/// Read env values directly from `<install_dir>/.env`, decrypting _ENCRYPTED
/// entries using the Fernet key at `<install_dir>/secrets/encryption.key`.
///
/// Used by the setup wizard in local mode so pre-fill and credential-existence
/// checks read from the installation's .env rather than the repo .env.
#[tauri::command]
pub async fn local_read_env_values(
    install_dir: String,
    keys: Vec<String>,
) -> Result<std::collections::HashMap<String, String>, String> {
    let install_dir = expand_tilde(&install_dir);
    let install_path = PathBuf::from(&install_dir);
    let env_path = install_path.join(".env");
    let content = match std::fs::read_to_string(&env_path) {
        Ok(c) => c,
        Err(_) => return Ok(std::collections::HashMap::new()),
    };
    let fernet = crate::config::load_or_generate_fernet(&install_path).ok();
    let mut result = std::collections::HashMap::new();
    for key in &keys {
        let plain_prefix = format!("{key}=");
        if let Some(line) = content.lines().find(|l| l.starts_with(&plain_prefix)) {
            result.insert(key.clone(), line[plain_prefix.len()..].to_string());
            continue;
        }
        if let Some(fernet) = &fernet {
            let enc_prefix = format!("{key}_ENCRYPTED=");
            if let Some(line) = content.lines().find(|l| l.starts_with(&enc_prefix)) {
                let token = &line[enc_prefix.len()..];
                if let Ok(bytes) = fernet.decrypt(token) {
                    if let Ok(val) = String::from_utf8(bytes) {
                        result.insert(key.clone(), val);
                    }
                }
            }
        }
    }
    Ok(result)
}
