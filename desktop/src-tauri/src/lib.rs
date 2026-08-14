use tauri::Listener;

mod ai_commands;
mod ai_models;
mod api;
mod api_commands;
mod config;
mod config_commands;
mod deep_link;
mod deep_link_commands;
mod docker;
mod docker_commands;
mod local_commands;
mod tesla_oauth_commands;
mod tray;
mod webauthn_commands;

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_store::Builder::default().build())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_log::Builder::new().build())
        .plugin(tauri_plugin_deep_link::init())
        .invoke_handler(tauri::generate_handler![
            // Docker lifecycle
            docker_commands::docker_check,
            docker_commands::docker_status,
            docker_commands::docker_start,
            docker_commands::docker_stop,
            docker_commands::docker_restart,
            docker_commands::docker_logs,
            // Config management
            config_commands::write_env_file,
            config_commands::read_env_template,
            config_commands::read_env_values,
            config_commands::get_compose_path,
            config_commands::set_project_dir,
            config_commands::is_project_dir_configured,
            config_commands::encrypt_store_value,
            config_commands::decrypt_store_value,
            config::generate_random_hex,
            config_commands::check_setup_complete,
            // API + auth
            api_commands::api_health_check,
            api_commands::acquire_oauth_token,
            api_commands::api_request,
            tesla_oauth_commands::start_tesla_oauth_window,
            tesla_oauth_commands::start_tesla_fleet_oauth_window,
            // AI model discovery
            ai_commands::fetch_provider_models,
            // Local (no-Docker) install
            local_commands::local_pick_dir,
            local_commands::local_install_run,
            local_commands::local_start,
            local_commands::local_stop,
            local_commands::local_health_check,
            local_commands::local_tail_log,
            local_commands::local_install_ready,
            local_commands::local_status,
            local_commands::local_write_env_entries,
            local_commands::local_read_env_values,
            // WebAuthn / biometric step-up
            webauthn_commands::touch_id_authenticate,
        ])
        .setup(|app| {
            // Extract bundled resources to app data dir on first launch so that
            // docker compose has a writable project directory without requiring a
            // separate git clone.
            if let Err(e) = crate::config_commands::bootstrap_app_data(app.handle()) {
                eprintln!("bootstrap_app_data: {e}");
            }

            // System tray
            tray::setup_tray(app)?;

            // Deep link handler for OAuth callbacks
            let handle = app.handle().clone();
            app.listen("deep-link://new-url", move |event: tauri::Event| {
                if let Ok(urls) = serde_json::from_str::<Vec<String>>(event.payload()) {
                    let parsed: Vec<url::Url> = urls
                        .iter()
                        .filter_map(|u| url::Url::parse(u).ok())
                        .collect();
                    deep_link_commands::handle_deep_link(&handle, parsed);
                }
            });

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
