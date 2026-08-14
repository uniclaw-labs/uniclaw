use serde::{Deserialize, Serialize};

#[derive(Debug, Serialize, Deserialize, PartialEq)]
pub struct TokenResponse {
    pub access_token: String,
    pub token_type: String,
    pub expires_in: u64,
    pub scope: String,
}

/// Resolve the mTLS certificate directory.
///
/// Priority: `UNICLAW_MTLS_DIR` env var → `<project_dir>/secrets/mtls` when a
/// project dir is known → `secrets/mtls` relative to cwd (dev mode).
fn mtls_dir() -> std::path::PathBuf {
    if let Ok(d) = std::env::var("UNICLAW_MTLS_DIR") {
        return std::path::PathBuf::from(d);
    }
    std::path::PathBuf::from("secrets/mtls")
}

/// Same as `mtls_dir()` but prefers `<project_dir>/secrets/mtls` when the
/// Tauri AppHandle is available (production app bundle, no cwd guarantee).
pub fn mtls_dir_with_app(app: &tauri::AppHandle) -> std::path::PathBuf {
    if let Ok(d) = std::env::var("UNICLAW_MTLS_DIR") {
        return std::path::PathBuf::from(d);
    }
    let project_dir = crate::config_commands::resolve_project_dir(app);
    let candidate = project_dir.join("secrets/mtls");
    if candidate.join("ca.crt").exists() {
        return candidate;
    }
    std::path::PathBuf::from("secrets/mtls")
}

/// Return true when the mTLS CA cert is present on disk.
#[allow(dead_code)] // non-app counterpart kept alongside the AppHandle variant
fn mtls_enabled() -> bool {
    mtls_dir().join("ca.crt").exists()
}

/// Build a reqwest Client using a specific mTLS directory.
fn build_mtls_client_from_dir(
    dir: &std::path::Path,
    timeout_secs: u64,
) -> Result<reqwest::Client, String> {
    let mut builder =
        reqwest::Client::builder().timeout(std::time::Duration::from_secs(timeout_secs));

    let ca_path = dir.join("ca.crt");
    if ca_path.exists() {
        let ca_bytes = std::fs::read(&ca_path).map_err(|e| format!("CA cert read: {e}"))?;
        let cert =
            reqwest::Certificate::from_pem(&ca_bytes).map_err(|e| format!("CA cert parse: {e}"))?;
        builder = builder.add_root_certificate(cert);

        let client_cert = dir.join("client.crt");
        let client_key = dir.join("client.key");
        if client_cert.exists() && client_key.exists() {
            let cert_pem =
                std::fs::read(&client_cert).map_err(|e| format!("client cert read: {e}"))?;
            let key_pem =
                std::fs::read(&client_key).map_err(|e| format!("client key read: {e}"))?;
            let mut combined = cert_pem;
            combined.extend_from_slice(&key_pem);
            let identity = reqwest::Identity::from_pem(&combined)
                .map_err(|e| format!("mTLS identity build: {e}"))?;
            builder = builder.identity(identity);
        }
    }

    builder.build().map_err(|e| e.to_string())
}

/// Build a reqwest Client that presents the mTLS client certificate when the
/// cert files are present, or a plain HTTP client when they are not.
///
/// Used by every Rust command that talks to the vehicle service so that Docker
/// (mTLS default-ON) and local (mTLS opt-in) modes are handled identically.
#[allow(dead_code)] // non-app counterpart kept alongside the AppHandle variant
pub fn build_mtls_client(timeout_secs: u64) -> Result<reqwest::Client, String> {
    build_mtls_client_from_dir(&mtls_dir(), timeout_secs)
}

/// Same as `build_mtls_client` but uses the project dir from the AppHandle to
/// locate certs — required when the app is running as a packaged bundle where
/// the cwd is not the project root.
pub fn build_mtls_client_with_app(
    app: &tauri::AppHandle,
    timeout_secs: u64,
) -> Result<reqwest::Client, String> {
    build_mtls_client_from_dir(&mtls_dir_with_app(app), timeout_secs)
}

/// Return the base URL for the vehicle API.
///
/// Checks `API_BASE` env var first.  If unset, auto-detects the scheme from
/// cert presence: `https://` when the mTLS CA cert exists, `http://` otherwise.
/// Validates that the resolved URL has a recognised scheme and host to prevent
/// SSRF / protocol-confusion attacks via a malicious `API_BASE` value.
#[allow(dead_code)] // non-app counterpart kept alongside the AppHandle variant
pub fn api_base() -> String {
    let mtls_on = mtls_dir().join("ca.crt").exists();
    let default = || {
        if mtls_on {
            "https://127.0.0.1:8100".to_string()
        } else {
            "http://127.0.0.1:8100".to_string()
        }
    };
    let raw = std::env::var("API_BASE").unwrap_or_else(|_| default());
    match url::Url::parse(&raw) {
        Ok(u)
            if u.host().is_some()
                && (u.scheme() == "https" || (!mtls_on && u.scheme() == "http")) =>
        {
            raw
        }
        _ => default(),
    }
}

/// Same as `api_base()` but uses the AppHandle to locate certs so the packaged
/// app resolves the correct project directory instead of relying on cwd.
pub fn api_base_with_app(app: &tauri::AppHandle) -> String {
    let dir = mtls_dir_with_app(app);
    let mtls_on = dir.join("ca.crt").exists();
    let default = || {
        if mtls_on {
            "https://127.0.0.1:8100".to_string()
        } else {
            "http://127.0.0.1:8100".to_string()
        }
    };
    let raw = std::env::var("API_BASE").unwrap_or_else(|_| default());
    match url::Url::parse(&raw) {
        Ok(u)
            if u.host().is_some()
                && (u.scheme() == "https" || (!mtls_on && u.scheme() == "http")) =>
        {
            raw
        }
        _ => default(),
    }
}

/// Build the OAuth2 client-credentials form parameters.
pub fn build_oauth_params<'a>(
    client_id: &'a str,
    client_secret: &'a str,
) -> Vec<(&'static str, &'a str)> {
    vec![
        ("grant_type", "client_credentials"),
        ("client_id", client_id),
        ("client_secret", client_secret),
        (
            "scope",
            "vehicles:read vehicles:write providers:read providers:write",
        ),
    ]
}

/// Parse an OAuth token response body, returning an error for non-2xx status.
pub fn parse_token_response(status: u16, body: &str) -> Result<TokenResponse, String> {
    if !(200..300).contains(&status) {
        return Err(format!("OAuth token error ({status}): {body}"));
    }
    serde_json::from_str::<TokenResponse>(body)
        .map_err(|e| format!("Failed to parse token response: {e}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    // ── api_base ────────────────────────────────────────────────

    #[test]
    fn api_base_default_and_env_override() {
        let original = std::env::var("API_BASE").ok();

        // Default without API_BASE set: scheme depends on cert presence.
        // In the test environment there are no certs, so http:// is expected.
        std::env::remove_var("API_BASE");
        let base = api_base();
        assert!(
            base == "http://127.0.0.1:8100" || base == "https://127.0.0.1:8100",
            "unexpected default: {base}"
        );

        std::env::set_var("API_BASE", "http://10.0.0.1:9000");
        assert_eq!(api_base(), "http://10.0.0.1:9000");

        match original {
            Some(v) => std::env::set_var("API_BASE", v),
            None => std::env::remove_var("API_BASE"),
        }
    }

    // ── build_oauth_params ──────────────────────────────────────

    #[test]
    fn oauth_params_structure() {
        let params = build_oauth_params("cid", "csec");
        assert_eq!(params.len(), 4);
        assert_eq!(params[0], ("grant_type", "client_credentials"));
        assert_eq!(params[1], ("client_id", "cid"));
        assert_eq!(params[2], ("client_secret", "csec"));
    }

    #[test]
    fn oauth_params_scope() {
        let params = build_oauth_params("a", "b");
        let scope = params.iter().find(|(k, _)| *k == "scope").unwrap().1;
        assert!(scope.contains("vehicles:read"));
        assert!(scope.contains("vehicles:write"));
        assert!(scope.contains("providers:read"));
        assert!(scope.contains("providers:write"));
    }

    // ── parse_token_response ────────────────────────────────────

    #[test]
    fn parse_token_response_success() {
        let body = r#"{"access_token":"tok","token_type":"bearer","expires_in":3600,"scope":"vehicles:read"}"#;
        let resp = parse_token_response(200, body).unwrap();
        assert_eq!(resp.access_token, "tok");
        assert_eq!(resp.token_type, "bearer");
        assert_eq!(resp.expires_in, 3600);
        assert_eq!(resp.scope, "vehicles:read");
    }

    #[test]
    fn parse_token_response_invalid_json() {
        let result = parse_token_response(200, "not json");
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("Failed to parse"));
    }

    #[test]
    fn parse_token_response_missing_fields() {
        let body = r#"{"access_token":"tok"}"#;
        let result = parse_token_response(200, body);
        assert!(result.is_err());
    }

    #[test]
    fn parse_token_response_error_status() {
        let result = parse_token_response(401, "Unauthorized");
        assert!(result.is_err());
        let err = result.unwrap_err();
        assert!(err.contains("401"));
        assert!(err.contains("Unauthorized"));
    }

    #[test]
    fn parse_token_response_error_empty_body() {
        let result = parse_token_response(500, "");
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("500"));
    }

    #[test]
    fn parse_token_response_boundary_299() {
        let body = r#"{"access_token":"t","token_type":"b","expires_in":1,"scope":"s"}"#;
        assert!(parse_token_response(299, body).is_ok());
    }

    #[test]
    fn parse_token_response_boundary_300() {
        let result = parse_token_response(300, "redirect");
        assert!(result.is_err());
    }

    // ── TokenResponse serde ─────────────────────────────────────

    #[test]
    fn token_response_round_trip() {
        let original = TokenResponse {
            access_token: "abc".to_string(),
            token_type: "bearer".to_string(),
            expires_in: 7200,
            scope: "read write".to_string(),
        };
        let json = serde_json::to_string(&original).unwrap();
        let parsed: TokenResponse = serde_json::from_str(&json).unwrap();
        assert_eq!(original, parsed);
    }
}
