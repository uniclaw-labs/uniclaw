use crate::api::{
    api_base_with_app, build_mtls_client_with_app, build_oauth_params, parse_token_response,
    TokenResponse,
};
use serde::Serialize;

/// Response envelope returned to TypeScript by `api_request`.
#[derive(Debug, Serialize)]
pub struct ApiResponse {
    pub status: u16,
    pub body: String,
}

/// Proxy all TypeScript `apiFetch` calls through Rust so the mTLS client
/// certificate is presented automatically.  WKWebView's native `fetch()` cannot
/// present client certificates, so every vehicle-API call is routed here.
#[tauri::command]
pub async fn api_request(
    app: tauri::AppHandle,
    method: String,
    path: String,
    token: Option<String>,
    body: Option<String>,
    headers: Option<Vec<(String, String)>>,
) -> Result<ApiResponse, String> {
    let base = api_base_with_app(&app);
    let client = build_mtls_client_with_app(&app, 10)?;
    let url = format!("{base}{path}");

    let mut req = match method.to_uppercase().as_str() {
        "POST" => client.post(&url),
        "PUT" => client.put(&url),
        "DELETE" => client.delete(&url),
        "PATCH" => client.patch(&url),
        _ => client.get(&url),
    };

    if let Some(t) = token {
        req = req.header("Authorization", format!("Bearer {t}"));
    }
    if let Some(ref b) = body {
        req = req
            .header("Content-Type", "application/json")
            .body(b.clone());
    }
    if let Some(hdrs) = headers {
        for (k, v) in hdrs {
            req = req.header(k, v);
        }
    }

    let resp = req
        .send()
        .await
        .map_err(|e| format!("Request to {url} failed: {e}"))?;
    let status = resp.status().as_u16();
    let body = resp
        .text()
        .await
        .map_err(|e| format!("Response read failed: {e}"))?;

    Ok(ApiResponse { status, body })
}

#[tauri::command]
pub async fn api_health_check(app: tauri::AppHandle) -> Result<bool, String> {
    let base = api_base_with_app(&app);
    let client = build_mtls_client_with_app(&app, 5)?;
    match client.get(format!("{base}/health")).send().await {
        Ok(resp) => Ok(resp.status().is_success()),
        Err(_) => Ok(false),
    }
}

#[tauri::command]
pub async fn acquire_oauth_token(
    app: tauri::AppHandle,
    client_id: String,
    client_secret: String,
) -> Result<TokenResponse, String> {
    let base = api_base_with_app(&app);
    let client = build_mtls_client_with_app(&app, 10)?;
    let params = build_oauth_params(&client_id, &client_secret);

    let resp = client
        .post(format!("{base}/oauth/token"))
        .form(&params)
        .send()
        .await
        .map_err(|e| format!("OAuth token request failed: {e}"))?;

    let status = resp.status().as_u16();
    let body = resp
        .text()
        .await
        .map_err(|e| format!("Failed to read response body: {e}"))?;

    parse_token_response(status, &body)
}
