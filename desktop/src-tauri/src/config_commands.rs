use std::collections::HashMap;
use std::path::PathBuf;
use tauri::Manager;

/// Find the project root by looking for docker-compose.yml.
/// In production the file is bundled in resource_dir; in dev mode we
/// walk up from cwd (the `desktop/` directory) until we find it.
pub fn resolve_project_dir(app: &tauri::AppHandle) -> PathBuf {
    if let Ok(dir) = app.path().resource_dir() {
        if dir.join("docker-compose.yml").exists() {
            return dir;
        }
    }
    crate::config::find_project_dir_from_cwd()
        .unwrap_or_else(|| std::env::current_dir().unwrap_or_default())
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
    std::fs::write(&env_path, result).map_err(|e| format!("Failed to write .env: {e}"))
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
pub async fn get_compose_path(app: tauri::AppHandle) -> Result<String, String> {
    Ok(resolve_project_dir(&app).to_string_lossy().to_string())
}
