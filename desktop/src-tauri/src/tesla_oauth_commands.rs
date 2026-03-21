use tauri::{Emitter, Manager};

#[tauri::command]
pub fn start_tesla_oauth_window(
    app: tauri::AppHandle,
    authorization_url: String,
) -> Result<(), String> {
    let parsed = url::Url::parse(&authorization_url)
        .map_err(|e| format!("Invalid Tesla authorization URL: {e}"))?;

    if parsed.scheme() != "https" {
        return Err("Tesla authorization URL must use https".to_string());
    }

    if parsed.host_str() != Some("auth.tesla.com") {
        return Err("Unexpected Tesla authorization host".to_string());
    }

    if !parsed.path().starts_with("/oauth2/") {
        return Err("Unexpected Tesla authorization path".to_string());
    }

    if let Some(existing) = app.get_webview_window("tesla-auth") {
        let _ = existing.show();
        let _ = existing.set_focus();
        return Ok(());
    }

    let app_handle = app.clone();

    tauri::WebviewWindowBuilder::new(
        &app,
        "tesla-auth",
        tauri::WebviewUrl::External(parsed),
    )
    .title("Tesla Sign In")
    .inner_size(520.0, 760.0)
    .resizable(true)
    .on_navigation(move |url| {
        if url.scheme() == "https"
            && url.host_str() == Some("auth.tesla.com")
            && url.path() == "/void/callback"
        {
            let url_str = url.as_str();
            if let Some(main) = app_handle.get_webview_window("main") {
                let _ = main.emit(
                    "tesla-oauth-callback",
                    serde_json::json!({ "callback_url": url_str }),
                );
                let _ = main.show();
                let _ = main.set_focus();
            }

            if let Some(oauth_window) = app_handle.get_webview_window("tesla-auth") {
                let _ = oauth_window.close();
            }

            return false;
        }

        true
    })
    .build()
    .map_err(|e| format!("Failed to open Tesla auth window: {e}"))?;

    Ok(())
}
