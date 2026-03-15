use crate::ai_models;

/// Fetch available models for a given AI provider.
///
/// Tries the provider's API first; on any error, returns a static fallback list.
/// This ensures the UI always gets a model list and never shows an error.
#[tauri::command]
pub async fn fetch_provider_models(
    provider: String,
    api_key: String,
) -> Result<Vec<ai_models::AiModel>, String> {
    if !["anthropic", "openai", "google"].contains(&provider.as_str()) {
        return Err(format!("Unsupported provider: {provider}"));
    }

    // If no key provided, return fallback list immediately
    if api_key.trim().is_empty() {
        return Ok(ai_models::fallback_models(&provider));
    }

    // Try API fetch, fall back to static list on any error
    match ai_models::fetch_models_from_api(&provider, &api_key).await {
        Ok(models) if !models.is_empty() => Ok(models),
        _ => Ok(ai_models::fallback_models(&provider)),
    }
}
