use std::path::PathBuf;
use tokio::process::Command;

fn compose_dir(app: &tauri::AppHandle) -> PathBuf {
    crate::config_commands::resolve_project_dir(app)
}

async fn run_compose(
    app: &tauri::AppHandle,
    args: &[&str],
) -> Result<std::process::Output, String> {
    let dir = compose_dir(app);
    // Use full path to docker to work with DMG apps that may not have /opt/homebrew/bin in PATH
    let docker_path = if std::path::Path::new("/usr/local/bin/docker").exists() {
        "/usr/local/bin/docker"
    } else {
        "docker" // Fall back to PATH lookup
    };
    Command::new(docker_path)
        .arg("compose")
        .args(args)
        .current_dir(&dir)
        .output()
        .await
        .map_err(|e| format!("Failed to run docker compose: {e}"))
}

#[tauri::command]
pub async fn docker_check() -> Result<crate::docker::DockerInfo, String> {
    // Use full path to docker to work with DMG apps that may not have /opt/homebrew/bin in PATH
    let docker_path = if std::path::Path::new("/usr/local/bin/docker").exists() {
        "/usr/local/bin/docker"
    } else {
        "docker" // Fall back to PATH lookup
    };

    let docker_running = Command::new(docker_path)
        .arg("info")
        .output()
        .await
        .map(|o| o.status.success())
        .unwrap_or(false);

    let compose_out = Command::new(docker_path)
        .args(["compose", "version", "--short"])
        .output()
        .await;

    let compose_data = compose_out
        .as_ref()
        .ok()
        .map(|o| (o.status.success(), o.stdout.as_slice()));

    Ok(crate::docker::build_docker_info(
        docker_running,
        compose_data,
    ))
}

#[tauri::command]
pub async fn docker_status(app: tauri::AppHandle) -> Result<crate::docker::DockerStatus, String> {
    let output = run_compose(&app, &["ps", "--format", "json", "-a"]).await?;
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    Ok(crate::docker::build_docker_status_from_output(
        output.status.success(),
        &stdout,
        &stderr,
    ))
}

#[tauri::command]
pub async fn docker_start(
    app: tauri::AppHandle,
    services: Option<Vec<String>>,
    build: Option<bool>,
    profiles: Option<Vec<String>>,
) -> Result<(), String> {
    let runtime_env = compose_dir(&app).join("secrets").join("runtime.env");
    if runtime_env.exists() {
        let _ = std::fs::remove_file(&runtime_env);
    }

    // If profiles not explicitly provided, auto-detect from AI_MODE in .env
    let resolved_profiles = match profiles {
        Some(p) => p,
        None => {
            let env_path = compose_dir(&app).join(".env");
            let env_content = std::fs::read_to_string(&env_path).unwrap_or_default();
            let ai_mode = crate::docker::read_ai_mode(&env_content);
            crate::docker::profiles_for_ai_mode(&ai_mode)
        }
    };

    let profile_refs = if resolved_profiles.is_empty() {
        None
    } else {
        Some(resolved_profiles)
    };

    let owned_args = crate::docker::build_start_args(
        services.as_deref(),
        build.unwrap_or(false),
        profile_refs.as_deref(),
    )?;
    let args: Vec<&str> = owned_args.iter().map(|s| s.as_str()).collect();

    let output = run_compose(&app, &args).await?;
    let stderr = String::from_utf8_lossy(&output.stderr);
    crate::docker::check_compose_result(output.status.success(), &stderr, "up")
}

#[tauri::command]
pub async fn docker_stop(app: tauri::AppHandle) -> Result<(), String> {
    let output = run_compose(&app, &["down"]).await?;
    let stderr = String::from_utf8_lossy(&output.stderr);
    crate::docker::check_compose_result(output.status.success(), &stderr, "down")
}

#[tauri::command]
pub async fn docker_restart(app: tauri::AppHandle, service: String) -> Result<(), String> {
    if !crate::docker::is_valid_compose_name(&service) {
        return Err(format!("Invalid service name: {service}"));
    }
    let output = run_compose(&app, &["restart", &service]).await?;
    let stderr = String::from_utf8_lossy(&output.stderr);
    crate::docker::check_compose_result(output.status.success(), &stderr, "restart")
}

#[tauri::command]
pub async fn docker_logs(
    app: tauri::AppHandle,
    service: Option<String>,
    lines: Option<u32>,
) -> Result<String, String> {
    let owned_args = crate::docker::build_logs_args(service.as_deref(), lines)?;
    let args: Vec<&str> = owned_args.iter().map(|s| s.as_str()).collect();

    let output = run_compose(&app, &args).await?;
    let stdout = String::from_utf8_lossy(&output.stdout);
    let stderr = String::from_utf8_lossy(&output.stderr);
    Ok(crate::docker::combine_compose_output(&stdout, &stderr))
}
