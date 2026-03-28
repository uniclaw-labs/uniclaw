use serde::{Deserialize, Serialize};

/// A model available from an AI provider.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct AiModel {
    pub id: String,
    pub display_name: String,
}

// ── Provider API response types ─────────────────────────────────────

#[derive(Deserialize)]
pub struct AnthropicModelsResponse {
    pub data: Vec<AnthropicModel>,
}

#[derive(Deserialize)]
pub struct AnthropicModel {
    pub id: String,
    pub display_name: Option<String>,
}

#[derive(Deserialize)]
pub struct OpenAiModelsResponse {
    pub data: Vec<OpenAiModel>,
}

#[derive(Deserialize)]
pub struct OpenAiModel {
    pub id: String,
}

#[derive(Deserialize)]
pub struct GoogleModelsResponse {
    pub models: Vec<GoogleModel>,
}

#[derive(Deserialize)]
pub struct GoogleModel {
    pub name: String,
    #[serde(rename = "displayName")]
    pub display_name: Option<String>,
    #[serde(rename = "supportedGenerationMethods", default)]
    pub supported_generation_methods: Vec<String>,
}

// ── Fallback model lists ────────────────────────────────────────────

pub fn fallback_models(provider: &str) -> Vec<AiModel> {
    match provider {
        "anthropic" => vec![
            AiModel {
                id: "claude-sonnet-4-6".into(),
                display_name: "Claude Sonnet 4.6".into(),
            },
            AiModel {
                id: "claude-sonnet-4-5-20250514".into(),
                display_name: "Claude Sonnet 4.5".into(),
            },
            AiModel {
                id: "claude-haiku-4-5-20250514".into(),
                display_name: "Claude Haiku 4.5".into(),
            },
        ],
        "openai" => vec![
            AiModel {
                id: "gpt-4o".into(),
                display_name: "GPT-4o".into(),
            },
            AiModel {
                id: "gpt-4o-mini".into(),
                display_name: "GPT-4o Mini".into(),
            },
            AiModel {
                id: "o3-mini".into(),
                display_name: "o3-mini".into(),
            },
        ],
        "google" => vec![
            AiModel {
                id: "gemini-2.0-flash".into(),
                display_name: "Gemini 2.0 Flash".into(),
            },
            AiModel {
                id: "gemini-2.5-flash-preview-05-20".into(),
                display_name: "Gemini 2.5 Flash".into(),
            },
            AiModel {
                id: "gemini-2.5-pro-preview-05-06".into(),
                display_name: "Gemini 2.5 Pro".into(),
            },
        ],
        _ => vec![],
    }
}

// ── Filter functions ────────────────────────────────────────────────

/// Filter Anthropic models to chat-relevant ones (claude-* only).
pub fn filter_anthropic_models(data: Vec<AnthropicModel>) -> Vec<AiModel> {
    let mut models: Vec<AiModel> = data
        .into_iter()
        .filter(|m| m.id.starts_with("claude-"))
        .map(|m| {
            let display = m.display_name.unwrap_or_else(|| m.id.clone());
            AiModel {
                id: m.id,
                display_name: display,
            }
        })
        .collect();
    models.sort_by(|a, b| b.id.cmp(&a.id));
    models.truncate(5);
    models
}

/// Filter OpenAI models to chat-relevant ones (gpt-*, o1-*, o3-*, o4-*).
pub fn filter_openai_models(data: Vec<OpenAiModel>) -> Vec<AiModel> {
    let chat_prefixes = ["gpt-", "o1-", "o3-", "o4-"];
    let exclude_terms = [
        "instruct",
        "realtime",
        "audio",
        "search",
        "tts",
        "embedding",
        "whisper",
        "dall-e",
    ];

    let mut models: Vec<AiModel> = data
        .into_iter()
        .filter(|m| {
            let id = m.id.to_lowercase();
            chat_prefixes.iter().any(|p| id.starts_with(p))
                && !exclude_terms.iter().any(|t| id.contains(t))
        })
        .map(|m| AiModel {
            display_name: m.id.clone(),
            id: m.id,
        })
        .collect();
    models.sort_by(|a, b| b.id.cmp(&a.id));
    models.truncate(5);
    models
}

/// Filter Google models to chat-relevant ones (gemini-* with generateContent).
pub fn filter_google_models(data: Vec<GoogleModel>) -> Vec<AiModel> {
    let mut models: Vec<AiModel> = data
        .into_iter()
        .filter(|m| {
            m.name.starts_with("models/gemini-")
                && m.supported_generation_methods
                    .iter()
                    .any(|method| method == "generateContent")
        })
        .map(|m| {
            let id = m
                .name
                .strip_prefix("models/")
                .unwrap_or(&m.name)
                .to_string();
            let display = m.display_name.unwrap_or_else(|| id.clone());
            AiModel {
                id,
                display_name: display,
            }
        })
        .collect();
    models.sort_by(|a, b| b.id.cmp(&a.id));
    models.truncate(5);
    models
}

// ── API fetch ───────────────────────────────────────────────────────

pub async fn fetch_models_from_api(provider: &str, api_key: &str) -> Result<Vec<AiModel>, String> {
    let client = reqwest::Client::builder()
        .timeout(std::time::Duration::from_secs(10))
        .build()
        .map_err(|e| format!("HTTP client error: {e}"))?;

    match provider {
        "anthropic" => {
            let resp = client
                .get("https://api.anthropic.com/v1/models")
                .header("x-api-key", api_key)
                .header("anthropic-version", "2023-06-01")
                .send()
                .await
                .map_err(|e| format!("Anthropic API error: {e}"))?;

            if !resp.status().is_success() {
                return Err(format!("Anthropic API returned {}", resp.status()));
            }

            let body: AnthropicModelsResponse = resp
                .json()
                .await
                .map_err(|e| format!("Failed to parse Anthropic response: {e}"))?;

            Ok(filter_anthropic_models(body.data))
        }
        "openai" => {
            let resp = client
                .get("https://api.openai.com/v1/models")
                .header("Authorization", format!("Bearer {api_key}"))
                .send()
                .await
                .map_err(|e| format!("OpenAI API error: {e}"))?;

            if !resp.status().is_success() {
                return Err(format!("OpenAI API returned {}", resp.status()));
            }

            let body: OpenAiModelsResponse = resp
                .json()
                .await
                .map_err(|e| format!("Failed to parse OpenAI response: {e}"))?;

            Ok(filter_openai_models(body.data))
        }
        "google" => {
            let url = "https://generativelanguage.googleapis.com/v1beta/models";
            let resp = client
                .get(url)
                .header("x-goog-api-key", api_key)
                .send()
                .await
                .map_err(|e| format!("Google AI API error: {e}"))?;

            if !resp.status().is_success() {
                return Err(format!("Google AI API returned {}", resp.status()));
            }

            let body: GoogleModelsResponse = resp
                .json()
                .await
                .map_err(|e| format!("Failed to parse Google response: {e}"))?;

            Ok(filter_google_models(body.models))
        }
        _ => Err(format!("Unknown provider: {provider}")),
    }
}

// ── Tests ───────────────────────────────────────────────────────────

#[cfg(test)]
mod tests {
    use super::*;

    // ── fallback_models ──

    #[test]
    fn fallback_anthropic_has_models() {
        let models = fallback_models("anthropic");
        assert_eq!(models.len(), 3);
        assert!(models.iter().all(|m| m.id.starts_with("claude-")));
    }

    #[test]
    fn fallback_openai_has_models() {
        let models = fallback_models("openai");
        assert_eq!(models.len(), 3);
        assert!(models.iter().any(|m| m.id.starts_with("gpt-")));
    }

    #[test]
    fn fallback_google_has_models() {
        let models = fallback_models("google");
        assert_eq!(models.len(), 3);
        assert!(models.iter().all(|m| m.id.starts_with("gemini-")));
    }

    #[test]
    fn fallback_unknown_returns_empty() {
        assert!(fallback_models("unknown").is_empty());
    }

    // ── filter_anthropic_models ──

    #[test]
    fn filter_anthropic_keeps_claude_only() {
        let data = vec![
            AnthropicModel {
                id: "claude-sonnet-4-6".into(),
                display_name: Some("Claude Sonnet 4.6".into()),
            },
            AnthropicModel {
                id: "voyage-3".into(),
                display_name: Some("Voyage 3".into()),
            },
        ];
        let filtered = filter_anthropic_models(data);
        assert_eq!(filtered.len(), 1);
        assert_eq!(filtered[0].id, "claude-sonnet-4-6");
    }

    #[test]
    fn filter_anthropic_uses_display_name() {
        let data = vec![AnthropicModel {
            id: "claude-haiku-4-5-20250514".into(),
            display_name: Some("Claude Haiku 4.5".into()),
        }];
        let filtered = filter_anthropic_models(data);
        assert_eq!(filtered[0].display_name, "Claude Haiku 4.5");
    }

    #[test]
    fn filter_anthropic_fallback_display_name() {
        let data = vec![AnthropicModel {
            id: "claude-new-model".into(),
            display_name: None,
        }];
        let filtered = filter_anthropic_models(data);
        assert_eq!(filtered[0].display_name, "claude-new-model");
    }

    #[test]
    fn filter_anthropic_limits_to_5() {
        let data: Vec<AnthropicModel> = (0..10)
            .map(|i| AnthropicModel {
                id: format!("claude-model-{i:02}"),
                display_name: None,
            })
            .collect();
        let filtered = filter_anthropic_models(data);
        assert_eq!(filtered.len(), 5);
    }

    // ── filter_openai_models ──

    #[test]
    fn filter_openai_keeps_gpt_and_o_models() {
        let data = vec![
            OpenAiModel {
                id: "gpt-4o".into(),
            },
            OpenAiModel {
                id: "gpt-4o-mini".into(),
            },
            OpenAiModel {
                id: "o3-mini".into(),
            },
            OpenAiModel {
                id: "text-embedding-3-small".into(),
            },
            OpenAiModel { id: "tts-1".into() },
            OpenAiModel {
                id: "dall-e-3".into(),
            },
            OpenAiModel {
                id: "whisper-1".into(),
            },
        ];
        let filtered = filter_openai_models(data);
        assert_eq!(filtered.len(), 3);
        let ids: Vec<&str> = filtered.iter().map(|m| m.id.as_str()).collect();
        assert!(ids.contains(&"gpt-4o"));
        assert!(ids.contains(&"gpt-4o-mini"));
        assert!(ids.contains(&"o3-mini"));
    }

    #[test]
    fn filter_openai_excludes_instruct_variants() {
        let data = vec![
            OpenAiModel {
                id: "gpt-3.5-turbo-instruct".into(),
            },
            OpenAiModel {
                id: "gpt-4o".into(),
            },
        ];
        let filtered = filter_openai_models(data);
        assert_eq!(filtered.len(), 1);
        assert_eq!(filtered[0].id, "gpt-4o");
    }

    #[test]
    fn filter_openai_limits_to_5() {
        let data: Vec<OpenAiModel> = (0..10)
            .map(|i| OpenAiModel {
                id: format!("gpt-model-{i:02}"),
            })
            .collect();
        let filtered = filter_openai_models(data);
        assert_eq!(filtered.len(), 5);
    }

    // ── filter_google_models ──

    #[test]
    fn filter_google_keeps_gemini_with_generate_content() {
        let data = vec![
            GoogleModel {
                name: "models/gemini-2.0-flash".into(),
                display_name: Some("Gemini 2.0 Flash".into()),
                supported_generation_methods: vec!["generateContent".into()],
            },
            GoogleModel {
                name: "models/text-embedding-004".into(),
                display_name: Some("Text Embedding".into()),
                supported_generation_methods: vec!["embedContent".into()],
            },
        ];
        let filtered = filter_google_models(data);
        assert_eq!(filtered.len(), 1);
        assert_eq!(filtered[0].id, "gemini-2.0-flash");
    }

    #[test]
    fn filter_google_strips_models_prefix() {
        let data = vec![GoogleModel {
            name: "models/gemini-2.0-flash".into(),
            display_name: Some("Gemini 2.0 Flash".into()),
            supported_generation_methods: vec!["generateContent".into()],
        }];
        let filtered = filter_google_models(data);
        assert_eq!(filtered[0].id, "gemini-2.0-flash");
        assert_eq!(filtered[0].display_name, "Gemini 2.0 Flash");
    }

    #[test]
    fn filter_google_excludes_non_gemini() {
        let data = vec![GoogleModel {
            name: "models/chat-bison-001".into(),
            display_name: Some("PaLM 2 Chat".into()),
            supported_generation_methods: vec!["generateContent".into()],
        }];
        let filtered = filter_google_models(data);
        assert!(filtered.is_empty());
    }

    #[test]
    fn filter_google_excludes_no_generate_content() {
        let data = vec![GoogleModel {
            name: "models/gemini-2.0-flash".into(),
            display_name: Some("Gemini 2.0 Flash".into()),
            supported_generation_methods: vec!["embedContent".into()],
        }];
        let filtered = filter_google_models(data);
        assert!(filtered.is_empty());
    }

    #[test]
    fn filter_google_limits_to_5() {
        let data: Vec<GoogleModel> = (0..10)
            .map(|i| GoogleModel {
                name: format!("models/gemini-model-{i:02}"),
                display_name: None,
                supported_generation_methods: vec!["generateContent".into()],
            })
            .collect();
        let filtered = filter_google_models(data);
        assert_eq!(filtered.len(), 5);
    }

    #[test]
    fn filter_google_fallback_display_name() {
        let data = vec![GoogleModel {
            name: "models/gemini-2.0-flash".into(),
            display_name: None,
            supported_generation_methods: vec!["generateContent".into()],
        }];
        let filtered = filter_google_models(data);
        assert_eq!(filtered[0].display_name, "gemini-2.0-flash");
    }
}
