use std::collections::HashMap;
use std::path::{Path, PathBuf};
use tauri::Manager;

/// Return the path to the saved project-dir marker file inside the app data dir.
fn project_dir_marker(app: &tauri::AppHandle) -> Option<PathBuf> {
    app.path()
        .app_data_dir()
        .ok()
        .map(|d| d.join("project_dir.txt"))
}

/// Ensure the app data directory and secrets/ subdirectory exist with correct
/// permissions. Called on every launch — idempotent.
pub fn bootstrap_app_data(app: &tauri::AppHandle) -> Result<(), Box<dyn std::error::Error>> {
    let app_data = app.path().app_data_dir()?;
    std::fs::create_dir_all(&app_data)?;
    let secrets_dir = app_data.join("secrets");
    std::fs::create_dir_all(&secrets_dir)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(&secrets_dir, std::fs::Permissions::from_mode(0o700))?;
    }
    Ok(())
}

/// Return true if a valid project directory (containing docker-compose.yml) has
/// been saved. Used by the frontend to decide whether to show the first-launch
/// project-directory picker dialog.
#[tauri::command]
pub fn is_project_dir_configured(app: tauri::AppHandle) -> bool {
    // Saved marker from a previous run
    if let Some(marker) = project_dir_marker(&app) {
        if let Ok(saved) = std::fs::read_to_string(&marker) {
            let p = PathBuf::from(saved.trim());
            if p.join("docker-compose.yml").exists() {
                return true;
            }
        }
    }
    // Dev mode: cwd walk finds the project
    crate::config::find_project_dir_from_cwd().is_some()
}

/// Find the project root by looking for docker-compose.yml.
///
/// Resolution order:
///   1. Saved project dir marker — written on any previous successful run or
///      when the user picks a directory via the first-launch prompt.
///   2. Walk up from cwd — dev mode fallback; persists the result so the next
///      launch skips the walk.
pub fn resolve_project_dir(app: &tauri::AppHandle) -> PathBuf {
    // 1. Saved project dir from a previous successful resolution
    if let Some(marker) = project_dir_marker(app) {
        if let Ok(saved) = std::fs::read_to_string(&marker) {
            let path_str = saved.trim();
            if !path_str.is_empty() {
                let p = PathBuf::from(path_str);
                if p.exists() && p.join("docker-compose.yml").exists() {
                    return p;
                }
            }
        }
    }

    // 2. Walk up from cwd
    if let Some(dir) = crate::config::find_project_dir_from_cwd() {
        save_project_dir(app, &dir);
        return dir;
    }

    std::env::current_dir().unwrap_or_default()
}

/// Persist the project directory so future launches can find it.
fn save_project_dir(app: &tauri::AppHandle, dir: &Path) {
    if let Some(marker) = project_dir_marker(app) {
        if let Some(parent) = marker.parent() {
            let _ = std::fs::create_dir_all(parent);
        }
        let _ = std::fs::write(&marker, dir.to_string_lossy().as_bytes());
    }
}

fn resolve_env_path(app: &tauri::AppHandle) -> PathBuf {
    resolve_project_dir(app).join(".env")
}

/// Read a single key from the project `.env`, decrypting `KEY_ENCRYPTED=` values
/// transparently. Returns `None` when the key is absent or decryption fails.
pub(crate) fn read_env_value(app: &tauri::AppHandle, key: &str) -> Option<String> {
    let project_dir = resolve_project_dir(app);
    let content = std::fs::read_to_string(project_dir.join(".env")).ok()?;
    let fernet = crate::config::load_or_generate_fernet(&project_dir).ok();

    let plain_prefix = format!("{key}=");
    if let Some(line) = content.lines().find(|l| l.starts_with(&plain_prefix)) {
        return Some(line[plain_prefix.len()..].to_string());
    }
    if let Some(fernet) = &fernet {
        let enc_prefix = format!("{key}_ENCRYPTED=");
        if let Some(line) = content.lines().find(|l| l.starts_with(&enc_prefix)) {
            let token = &line[enc_prefix.len()..];
            if let Ok(bytes) = fernet.decrypt(token) {
                return String::from_utf8(bytes).ok();
            }
        }
    }
    None
}

fn resolve_template_path(app: &tauri::AppHandle) -> PathBuf {
    resolve_project_dir(app).join(".env.example")
}

#[tauri::command]
pub async fn write_env_file(
    app: tauri::AppHandle,
    entries: HashMap<String, String>,
) -> Result<(), String> {
    let project_dir = resolve_project_dir(&app);
    let env_path = project_dir.join(".env");
    let fernet = crate::config::load_or_generate_fernet(&project_dir)?;
    let existing = std::fs::read_to_string(&env_path).unwrap_or_default();
    let result = crate::config::apply_env_entries(&existing, &entries, &fernet)?;
    std::fs::write(&env_path, &result).map_err(|e| format!("Failed to write .env: {e}"))?;
    // Persist so DMG launches can find the project dir
    save_project_dir(&app, &project_dir);
    Ok(())
}

#[tauri::command]
pub async fn read_env_template(
    app: tauri::AppHandle,
) -> Result<Vec<crate::config::EnvEntry>, String> {
    let path = resolve_template_path(&app);
    let content =
        std::fs::read_to_string(&path).map_err(|e| format!("Failed to read .env.example: {e}"))?;
    Ok(crate::config::parse_env_template(&content))
}

#[tauri::command]
pub async fn read_env_values(
    app: tauri::AppHandle,
    keys: Vec<String>,
) -> Result<HashMap<String, String>, String> {
    let project_dir = resolve_project_dir(&app);
    let env_path = project_dir.join(".env");
    let content = match std::fs::read_to_string(&env_path) {
        Ok(c) => c,
        Err(_) => return Ok(HashMap::new()),
    };

    // Load Fernet only when the file exists (needed to decrypt KEY_ENCRYPTED= entries).
    let fernet = crate::config::load_or_generate_fernet(&project_dir).ok();

    let mut result = HashMap::new();
    for key in &keys {
        // 1. Plain text: KEY=value
        let plain_prefix = format!("{key}=");
        if let Some(line) = content.lines().find(|l| l.starts_with(&plain_prefix)) {
            result.insert(key.clone(), line[plain_prefix.len()..].to_string());
            continue;
        }
        // 2. Encrypted: KEY_ENCRYPTED=token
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

#[tauri::command]
pub async fn check_setup_complete(app: tauri::AppHandle) -> Result<bool, String> {
    let env_path = resolve_env_path(&app);
    let content = match std::fs::read_to_string(&env_path) {
        Ok(c) => c,
        Err(_) => return Ok(false),
    };
    Ok(crate::config::env_has_oauth_secret(&content))
}

#[tauri::command]
pub async fn encrypt_store_value(app: tauri::AppHandle, value: String) -> Result<String, String> {
    let dir = resolve_project_dir(&app);
    let fernet = crate::config::load_or_generate_fernet(&dir)?;
    Ok(fernet.encrypt(value.as_bytes()))
}

#[tauri::command]
pub async fn decrypt_store_value(app: tauri::AppHandle, token: String) -> Result<String, String> {
    let dir = resolve_project_dir(&app);
    let fernet = crate::config::load_or_generate_fernet(&dir)?;
    match fernet.decrypt(&token) {
        Ok(decrypted) => String::from_utf8(decrypted)
            .map_err(|e| format!("Invalid UTF-8 in decrypted value: {e}")),
        Err(_) => {
            // Legacy plaintext value stored before encryption was introduced.
            // Return as-is so existing installations keep working; the next
            // setup run will re-encrypt the secret with the current key.
            Ok(token)
        }
    }
}

#[tauri::command]
pub async fn get_compose_path(app: tauri::AppHandle) -> Result<String, String> {
    Ok(resolve_project_dir(&app).to_string_lossy().to_string())
}

#[tauri::command]
pub async fn set_project_dir(app: tauri::AppHandle, path: String) -> Result<(), String> {
    let dir = std::fs::canonicalize(&path).map_err(|e| format!("Invalid path: {e}"))?;
    if !dir.join("docker-compose.yml").exists() {
        return Err(format!("No docker-compose.yml found in {}", dir.display()));
    }
    save_project_dir(&app, &dir.to_path_buf());
    Ok(())
}
