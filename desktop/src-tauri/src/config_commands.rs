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

/// Find the project root by looking for docker-compose.yml.
/// Checks (in order): Tauri resource dir, saved marker from a previous run,
/// walk-up from cwd. When found via cwd, the path is persisted so that
/// production (DMG) launches can locate the project even when cwd is `/`.
pub fn resolve_project_dir(app: &tauri::AppHandle) -> PathBuf {
    // 1. Bundled resource dir (future-proofing)
    if let Ok(dir) = app.path().resource_dir() {
        if dir.join("docker-compose.yml").exists() {
            return dir;
        }
    }

    // 2. Saved project dir from a previous successful resolution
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

    // 3. Walk up from cwd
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
pub async fn check_setup_complete(app: tauri::AppHandle) -> Result<bool, String> {
    let env_path = resolve_env_path(&app);
    let content = match std::fs::read_to_string(&env_path) {
        Ok(c) => c,
        Err(_) => return Ok(false),
    };
    Ok(crate::config::env_has_api_token(&content))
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
