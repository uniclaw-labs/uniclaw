use tauri::{Emitter, Manager};

/// Validate a Tesla OAuth2 authorization URL.
///
/// Returns the parsed `Url` if valid, or an error message if the URL
/// fails any of the required checks (scheme, host, path prefix).
pub fn validate_tesla_auth_url(authorization_url: &str) -> Result<url::Url, String> {
    let parsed = url::Url::parse(authorization_url)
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

    Ok(parsed)
}

#[tauri::command]
pub fn start_tesla_oauth_window(
    app: tauri::AppHandle,
    authorization_url: String,
) -> Result<(), String> {
    let parsed = validate_tesla_auth_url(&authorization_url)?;

    if let Some(existing) = app.get_webview_window("tesla-auth") {
        let _ = existing.show();
        let _ = existing.set_focus();
        return Ok(());
    }

    let app_handle = app.clone();

    tauri::WebviewWindowBuilder::new(&app, "tesla-auth", tauri::WebviewUrl::External(parsed))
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

/// Open a Tesla OAuth2 sign-in window for the Fleet API authorization_code flow.
///
/// Intercepts navigation to `http://localhost:8085/callback` (the registered
/// redirect_uri) and emits a `tesla-fleet-oauth-callback` event to the main
/// window with the full callback URL so the frontend can exchange the code.
#[tauri::command]
pub fn start_tesla_fleet_oauth_window(
    app: tauri::AppHandle,
    authorization_url: String,
) -> Result<(), String> {
    let parsed = validate_tesla_auth_url(&authorization_url)?;

    if let Some(existing) = app.get_webview_window("tesla-fleet-auth") {
        let _ = existing.show();
        let _ = existing.set_focus();
        return Ok(());
    }

    let app_handle = app.clone();

    tauri::WebviewWindowBuilder::new(
        &app,
        "tesla-fleet-auth",
        tauri::WebviewUrl::External(parsed),
    )
    .title("Tesla Fleet API Sign In")
    .inner_size(520.0, 760.0)
    .resizable(true)
    .on_navigation(move |url| {
        // Intercept the redirect to the registered callback URI
        let is_callback = url.host_str() == Some("localhost")
            && url.port() == Some(8085)
            && url.path() == "/callback";

        if is_callback {
            let url_str = url.as_str();
            if let Some(main) = app_handle.get_webview_window("main") {
                let _ = main.emit(
                    "tesla-fleet-oauth-callback",
                    serde_json::json!({ "callback_url": url_str }),
                );
                let _ = main.show();
                let _ = main.set_focus();
            }

            if let Some(oauth_window) = app_handle.get_webview_window("tesla-fleet-auth") {
                let _ = oauth_window.close();
            }

            return false;
        }

        true
    })
    .build()
    .map_err(|e| format!("Failed to open Tesla Fleet auth window: {e}"))?;

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    // ── Valid URL ─────────────────────────────────────────────────

    #[test]
    fn accepts_valid_oauth2_url() {
        let url = "https://auth.tesla.com/oauth2/v3/authorize?client_id=abc";
        assert!(validate_tesla_auth_url(url).is_ok());
    }

    #[test]
    fn returns_parsed_url_on_success() {
        let url = "https://auth.tesla.com/oauth2/v3/authorize";
        let parsed = validate_tesla_auth_url(url).unwrap();
        assert_eq!(parsed.host_str(), Some("auth.tesla.com"));
        assert_eq!(parsed.scheme(), "https");
    }

    // ── Scheme checks ─────────────────────────────────────────────

    #[test]
    fn rejects_http_scheme() {
        let url = "http://auth.tesla.com/oauth2/v3/authorize";
        let err = validate_tesla_auth_url(url).unwrap_err();
        assert!(err.contains("https"), "expected https error, got: {err}");
    }

    #[test]
    fn rejects_ftp_scheme() {
        let url = "ftp://auth.tesla.com/oauth2/v3/authorize";
        let err = validate_tesla_auth_url(url).unwrap_err();
        assert!(err.contains("https"));
    }

    // ── Host checks ───────────────────────────────────────────────

    #[test]
    fn rejects_wrong_host() {
        let url = "https://evil.example.com/oauth2/v3/authorize";
        let err = validate_tesla_auth_url(url).unwrap_err();
        assert!(err.contains("host"), "expected host error, got: {err}");
    }

    #[test]
    fn rejects_tesla_subdomain_spoof() {
        let url = "https://auth.tesla.com.evil.com/oauth2/v3/authorize";
        let err = validate_tesla_auth_url(url).unwrap_err();
        assert!(err.contains("host"));
    }

    #[test]
    fn rejects_empty_host() {
        // file:// URLs have no host
        let result = validate_tesla_auth_url("file:///oauth2/v3/authorize");
        assert!(result.is_err());
    }

    // ── Path checks ───────────────────────────────────────────────

    #[test]
    fn rejects_path_not_starting_with_oauth2() {
        let url = "https://auth.tesla.com/login/authorize";
        let err = validate_tesla_auth_url(url).unwrap_err();
        assert!(err.contains("path"), "expected path error, got: {err}");
    }

    #[test]
    fn rejects_root_path() {
        let url = "https://auth.tesla.com/";
        let err = validate_tesla_auth_url(url).unwrap_err();
        assert!(err.contains("path"));
    }

    #[test]
    fn accepts_oauth2_path_with_query_and_fragment() {
        let url = "https://auth.tesla.com/oauth2/v3/authorize?scope=openid&state=abc#top";
        assert!(validate_tesla_auth_url(url).is_ok());
    }

    // ── Malformed URL ─────────────────────────────────────────────

    #[test]
    fn rejects_empty_string() {
        let err = validate_tesla_auth_url("").unwrap_err();
        assert!(err.contains("Invalid Tesla authorization URL"));
    }

    #[test]
    fn rejects_plain_string() {
        let err = validate_tesla_auth_url("not-a-url").unwrap_err();
        assert!(err.contains("Invalid Tesla authorization URL"));
    }

    #[test]
    fn rejects_url_without_scheme() {
        let err = validate_tesla_auth_url("auth.tesla.com/oauth2/v3/authorize").unwrap_err();
        assert!(err.contains("Invalid Tesla authorization URL"));
    }
}
