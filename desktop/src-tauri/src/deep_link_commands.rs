use tauri::{Emitter, Manager};

/// Handle deep link URLs by parsing and forwarding to the frontend.
pub fn handle_deep_link(app: &tauri::AppHandle, urls: Vec<url::Url>) {
    for cb in crate::deep_link::parse_oauth_callbacks(&urls) {
        if let Some(window) = app.get_webview_window("main") {
            let _ = window.emit(
                "oauth-callback",
                serde_json::json!({ "code": cb.code, "state": cb.state }),
            );
            let _ = window.show();
            let _ = window.set_focus();
        }
    }
}
