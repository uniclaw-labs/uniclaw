use crate::api::{api_base, build_oauth_params, parse_token_response, TokenResponse};

#[tauri::command]
pub async fn api_health_check() -> Result<bool, String> {
    let base = api_base();
    let client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(5))
        .build()
        .map_err(|e| e.to_string())?;

    match client.get(format!("{base}/health")).send().await {
        Ok(resp) => Ok(resp.status().is_success()),
        Err(_) => Ok(false),
    }
}

#[tauri::command]
pub async fn acquire_oauth_token(
    client_id: String,
    client_secret: String,
) -> Result<TokenResponse, String> {
    let base = api_base();
    let client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(10))
        .build()
        .map_err(|e| e.to_string())?;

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
