use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::path::{Path, PathBuf};

/// Allowed .env keys that the desktop app may write.
/// Sensitive infrastructure keys (JWT secret, service host/port) are excluded.
pub const ALLOWED_ENV_KEYS: &[&str] = &[
    // ── Core ──
    "VEHICLE_PROVIDER",
    "VEHICLE_SERVICE_URL",
    "DEMO_ENABLED",
    // ── Kia Connect ──
    "KIA_USERNAME",
    "KIA_PASSWORD",
    "KIA_VEHICLE_ID",
    "KIA_OTP_NOTIFY_TYPE",
    // ── Hyundai / Genesis ──
    "HYUNDAI_KIA_USERNAME",
    "HYUNDAI_KIA_PASSWORD",
    "HYUNDAI_KIA_BRAND",
    "HYUNDAI_KIA_REGION",
    "HYUNDAI_KIA_PIN",
    // ── Toyota ──
    "TOYOTA_USERNAME",
    "TOYOTA_PASSWORD",
    "TOYOTA_REGION",
    // ── Honda ──
    "HONDA_USERNAME",
    "HONDA_PASSWORD",
    "HONDA_REGION",
    // ── Nissan ──
    "NISSAN_USERNAME",
    "NISSAN_PASSWORD",
    "NISSAN_REGION",
    // ── Mazda ──
    "MAZDA_EMAIL",
    "MAZDA_PASSWORD",
    "MAZDA_REGION",
    // ── Subaru ──
    "SUBARU_USERNAME",
    "SUBARU_PASSWORD",
    "SUBARU_DEVICE_ID",
    "SUBARU_PIN",
    "SUBARU_DEVICE_NAME",
    // ── BMW ──
    "BMW_USERNAME",
    "BMW_PASSWORD",
    "BMW_VIN",
    "BMW_REGION",
    // ── Mercedes-Benz ──
    "MERCEDES_CLIENT_ID",
    "MERCEDES_CLIENT_SECRET",
    "MERCEDES_ACCESS_TOKEN",
    "MERCEDES_REFRESH_TOKEN",
    // ── Audi ──
    "AUDI_USERNAME",
    "AUDI_PASSWORD",
    "AUDI_COUNTRY",
    "AUDI_SPIN",
    // ── Volkswagen ──
    "VOLKSWAGEN_USERNAME",
    "VOLKSWAGEN_PASSWORD",
    // ── Porsche ──
    "PORSCHE_USERNAME",
    "PORSCHE_PASSWORD",
    // ── Volvo ──
    "VOLVO_USERNAME",
    "VOLVO_PASSWORD",
    "VOLVO_VCC_API_KEY",
    // ── Renault ──
    "RENAULT_USERNAME",
    "RENAULT_PASSWORD",
    "RENAULT_LOCALE",
    "RENAULT_ACCOUNT_ID",
    // ── Polestar ──
    "POLESTAR_USERNAME",
    "POLESTAR_PASSWORD",
    // ── Skoda ──
    "SKODA_USERNAME",
    "SKODA_PASSWORD",
    // ── SEAT ──
    "SEAT_USERNAME",
    "SEAT_PASSWORD",
    // ── CUPRA ──
    "CUPRA_USERNAME",
    "CUPRA_PASSWORD",
    // ── Stellantis ──
    "STELLANTIS_USERNAME",
    "STELLANTIS_PASSWORD",
    "STELLANTIS_BRAND",
    "STELLANTIS_CLIENT_ID",
    "STELLANTIS_CLIENT_SECRET",
    // ── Tesla ──
    "TESLA_CLIENT_ID",
    "TESLA_CLIENT_SECRET",
    "TESLA_FLEET_REGION",
    "TESLA_FLEET_DOMAIN",
    "TESLA_ACCESS_TOKEN",
    "TESLA_REFRESH_TOKEN",
    "TESLA_VIN",
    "TESLA_USERNAME",
    "TESLA_PASSWORD",
    "TESLA_ACCOUNT_TYPE",
    // ── Ford ──
    "FORD_USERNAME",
    "FORD_PASSWORD",
    "FORD_VIN",
    // ── Chevrolet / GM (OnStar) ──
    "ONSTAR_USERNAME",
    "ONSTAR_PASSWORD",
    "ONSTAR_PIN",
    "ONSTAR_VIN",
    // ── Rivian ──
    "RIVIAN_USERNAME",
    "RIVIAN_PASSWORD",
    "RIVIAN_OTP_NOTIFY_TYPE",
    // ── Lucid ──
    "LUCID_USERNAME",
    "LUCID_PASSWORD",
    // ── Jaguar / Land Rover ──
    "JLR_USERNAME",
    "JLR_PASSWORD",
    // ── BYD ──
    "BYD_USERNAME",
    "BYD_PASSWORD",
    // ── NIO ──
    "NIO_USERNAME",
    "NIO_PASSWORD",
    // ── XPeng ──
    "XPENG_USERNAME",
    "XPENG_PASSWORD",
    // ── Channels ──
    "ENABLE_WHATSAPP",
    "WHATSAPP_PHONE",
    "WHATSAPP_ALLOWED",
    "WHATSAPP_ALLOWED_CHAT",
    "ENABLE_TELEGRAM",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_ALLOWED_USER",
    "ENABLE_DISCORD",
    "DISCORD_BOT_TOKEN",
    "DISCORD_ALLOWED_USERS",
    "DISCORD_CLIENT_ID",
    "ENABLE_SLACK",
    "SLACK_BOT_TOKEN",
    "SLACK_APP_TOKEN",
    "SLACK_ALLOWED_USERS",
    "SLACK_CLIENT_ID",
    "SLACK_CLIENT_SECRET",
    "ENABLE_MATRIX",
    "MATRIX_HOMESERVER",
    "MATRIX_ACCESS_TOKEN",
    "MATRIX_ALLOWED_USERS",
    "ENABLE_MATTERMOST",
    "MATTERMOST_URL",
    "MATTERMOST_TOKEN",
    "MATTERMOST_ALLOWED_USERS",
    "ENABLE_IRC",
    "IRC_SERVER",
    "IRC_PORT",
    "IRC_NICK",
    "IRC_CHANNELS",
    "IRC_ALLOWED_USERS",
    "ENABLE_LARK",
    "LARK_APP_ID",
    "LARK_APP_SECRET",
    "LARK_ALLOWED_USERS",
    "ENABLE_EMAIL",
    "EMAIL_IMAP_HOST",
    "EMAIL_SMTP_HOST",
    "EMAIL_USERNAME",
    "EMAIL_PASSWORD",
    "EMAIL_ALLOWED_SENDERS",
    "ENABLE_WEBHOOK",
    "WEBHOOK_SECRET",
    "WEBHOOK_PORT",
    "ENABLE_WHATSAPP_BUSINESS",
    "WHATSAPP_BUSINESS_TOKEN",
    "WHATSAPP_BUSINESS_PHONE_ID",
    "WHATSAPP_VERIFY_TOKEN",
    "META_APP_ID",
    "META_APP_SECRET",
    "UNICLAW_PUBLIC_URL",
    "ENABLE_CLI",
    // ── AI ──
    "AI_MODE",
    "AI_MODEL",
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GOOGLE_AI_API_KEY",
    "OLLAMA_MODEL",
    // ── OAuth (setup-generated secrets) ──
    "OAUTH_JWT_SECRET",
    "OAUTH_ZEROCLAW_CLIENT_ID",
    "OAUTH_ZEROCLAW_CLIENT_SECRET",
    "OAUTH_ALEXA_CLIENT_ID",
    "OAUTH_ALEXA_CLIENT_SECRET",
    "OAUTH_GOOGLE_HOME_CLIENT_ID",
    "OAUTH_GOOGLE_HOME_CLIENT_SECRET",
    "OAUTH_COMMAND_ROUTER_CLIENT_ID",
    "OAUTH_COMMAND_ROUTER_CLIENT_SECRET",
    "OAUTH_DESKTOP_CLIENT_ID",
    "OAUTH_DESKTOP_CLIENT_SECRET",
    // ── Generic provider credentials ──
    "PROVIDER_USERNAME",
    "PROVIDER_PASSWORD",
    "PROVIDER_VIN",
    "PROVIDER_REGION",
    "PROVIDER_PIN",
];

/// Keywords that mark an env var as sensitive — must match Python encrypt.py.
const SENSITIVE_KEYWORDS: &[&str] = &[
    "PASSWORD",
    "TOKEN",
    "KEY",
    "SECRET", // credentials
    "USERNAME",
    "EMAIL",
    "USER", // identity
    "PHONE",
    "ALLOWED", // contact info
    "VEHICLE_ID",
    "OTP", // provider-specific PII
];

/// Returns true if the variable name contains a sensitive keyword.
pub fn is_sensitive(var_name: &str) -> bool {
    let upper = var_name.to_uppercase();
    SENSITIVE_KEYWORDS.iter().any(|kw| upper.contains(kw))
}

/// Load an existing Fernet key or generate a new one at `secrets/encryption.key`.
pub fn load_or_generate_fernet(project_dir: &Path) -> Result<fernet::Fernet, String> {
    let key_path = project_dir.join("secrets").join("encryption.key");

    let key_str = if key_path.exists() {
        std::fs::read_to_string(&key_path)
            .map_err(|e| format!("Failed to read encryption key: {e}"))?
            .trim()
            .to_string()
    } else {
        let key = fernet::Fernet::generate_key();
        let secrets_dir = key_path.parent().unwrap();
        std::fs::create_dir_all(secrets_dir)
            .map_err(|e| format!("Failed to create secrets dir: {e}"))?;
        std::fs::write(&key_path, format!("{key}\n"))
            .map_err(|e| format!("Failed to write encryption key: {e}"))?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(&key_path, std::fs::Permissions::from_mode(0o600));
        }
        key
    };

    fernet::Fernet::new(&key_str).ok_or_else(|| "Invalid Fernet key".to_string())
}

#[derive(Debug, Serialize, Deserialize)]
pub struct EnvEntry {
    pub key: String,
    pub value: String,
    pub comment: String,
}

/// Check if a key is in the allowed list.
pub fn is_key_allowed(key: &str) -> bool {
    ALLOWED_ENV_KEYS.contains(&key)
}

/// Parse a .env.example template string into entries.
pub fn parse_env_template(content: &str) -> Vec<EnvEntry> {
    let mut entries = Vec::new();
    let mut current_comment = String::new();

    for line in content.lines() {
        let trimmed = line.trim();
        if trimmed.starts_with('#') {
            current_comment = trimmed.trim_start_matches('#').trim().to_string();
        } else if let Some((key, value)) = trimmed.split_once('=') {
            entries.push(EnvEntry {
                key: key.to_string(),
                value: value.to_string(),
                comment: std::mem::take(&mut current_comment),
            });
        } else if trimmed.is_empty() {
            current_comment.clear();
        }
    }

    entries
}

/// Apply entries to existing .env content, encrypting sensitive values.
/// Keys must be pre-validated against the allowlist.
pub fn apply_env_entries(
    existing: &str,
    entries: &HashMap<String, String>,
    fernet: &fernet::Fernet,
) -> Result<String, String> {
    for key in entries.keys() {
        if !is_key_allowed(key) {
            return Err(format!("Key '{key}' is not in the allowed list"));
        }
    }

    let mut lines: Vec<String> = existing.lines().map(|l| l.to_string()).collect();

    for (key, value) in entries {
        // Remove stale _ENCRYPTED versions and their comments
        let encrypted_prefix = format!("{key}_ENCRYPTED=");
        let removal_comment = format!("# {key} removed");
        lines.retain(|line| {
            !line.starts_with(&encrypted_prefix) && !line.starts_with(&removal_comment)
        });

        if is_sensitive(key) && !value.is_empty() {
            // Sensitive value: encrypt and write as KEY_ENCRYPTED=<token>
            let plain_prefix = format!("{key}=");
            lines.retain(|line| !line.starts_with(&plain_prefix));

            let encrypted = fernet.encrypt(value.as_bytes());
            lines.push(format!("{key}_ENCRYPTED={encrypted}"));
            lines.push(format!("# {key} removed — encrypted above"));
        } else {
            // Non-sensitive or empty: write as plain text
            let prefix = format!("{key}=");
            let mut found = false;
            for line in &mut lines {
                if line.starts_with(&prefix) {
                    *line = format!("{key}={value}");
                    found = true;
                    break;
                }
            }
            if !found {
                lines.push(format!("{key}={value}"));
            }
        }
    }

    Ok(lines.join("\n") + "\n")
}

/// Check if .env content marks setup as complete. Setup writes the zeroclaw
/// OAuth client secret (plain or encrypted) once provisioning has succeeded.
pub fn env_has_oauth_secret(content: &str) -> bool {
    content.lines().any(|line| {
        (line.starts_with("OAUTH_ZEROCLAW_CLIENT_SECRET=")
            && line.len() > "OAUTH_ZEROCLAW_CLIENT_SECRET=".len())
            || (line.starts_with("OAUTH_ZEROCLAW_CLIENT_SECRET_ENCRYPTED=")
                && line.len() > "OAUTH_ZEROCLAW_CLIENT_SECRET_ENCRYPTED=".len())
    })
}

/// Try to find the project root by walking up from cwd looking for docker-compose.yml.
pub fn find_project_dir_from_cwd() -> Option<PathBuf> {
    let mut dir = std::env::current_dir().ok()?;
    for _ in 0..5 {
        if dir.join("docker-compose.yml").exists() {
            return Some(dir);
        }
        if !dir.pop() {
            break;
        }
    }
    None
}

#[tauri::command]
pub fn generate_random_hex(length: usize) -> Result<String, String> {
    use std::fmt::Write;
    if length == 0 || length > 128 {
        return Err("Length must be between 1 and 128".to_string());
    }
    let mut buf = vec![0u8; length];
    getrandom::fill(&mut buf).map_err(|e| format!("Failed to generate random bytes: {e}"))?;
    let mut hex = String::with_capacity(length * 2);
    for byte in &buf {
        write!(hex, "{byte:02x}").unwrap();
    }
    Ok(hex)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn test_fernet() -> fernet::Fernet {
        let key = fernet::Fernet::generate_key();
        fernet::Fernet::new(&key).unwrap()
    }

    // ── Sensitivity detection tests ──────────────────────────────

    #[test]
    fn sensitive_keywords_detected() {
        assert!(is_sensitive("KIA_USERNAME"));
        assert!(is_sensitive("KIA_PASSWORD"));
        assert!(is_sensitive("ANTHROPIC_API_KEY"));
        assert!(is_sensitive("OAUTH_DESKTOP_CLIENT_SECRET"));
        assert!(is_sensitive("TELEGRAM_BOT_TOKEN"));
        assert!(is_sensitive("WHATSAPP_PHONE"));
        assert!(is_sensitive("TELEGRAM_ALLOWED_USER"));
        assert!(is_sensitive("KIA_VEHICLE_ID"));
        assert!(is_sensitive("KIA_OTP_NOTIFY_TYPE"));
        assert!(is_sensitive("EMAIL_USERNAME"));
    }

    #[test]
    fn non_sensitive_keywords_not_detected() {
        assert!(!is_sensitive("VEHICLE_PROVIDER"));
        assert!(!is_sensitive("VEHICLE_SERVICE_URL"));
        assert!(!is_sensitive("DEMO_ENABLED"));
        assert!(!is_sensitive("ENABLE_TELEGRAM"));
        assert!(!is_sensitive("ENABLE_DISCORD"));
        assert!(!is_sensitive("STELLANTIS_BRAND"));
        assert!(!is_sensitive("BMW_REGION"));
        assert!(!is_sensitive("IRC_PORT"));
        assert!(!is_sensitive("IRC_SERVER"));
        assert!(!is_sensitive("IRC_NICK"));
        assert!(!is_sensitive("IRC_CHANNELS"));
    }

    // ── Key allowlist tests ──────────────────────────────────────

    #[test]
    fn allowed_key_passes() {
        assert!(is_key_allowed("KIA_USERNAME"));
        assert!(is_key_allowed("BMW_PASSWORD"));
        assert!(is_key_allowed("VEHICLE_PROVIDER"));
        assert!(is_key_allowed("OAUTH_DESKTOP_CLIENT_ID"));
        assert!(is_key_allowed("OAUTH_DESKTOP_CLIENT_SECRET"));
    }

    #[test]
    fn disallowed_key_rejected() {
        assert!(!is_key_allowed("VEHICLE_SERVICE_HOST"));
        assert!(!is_key_allowed("VEHICLE_SERVICE_PORT"));
        assert!(!is_key_allowed("RANDOM_KEY"));
        assert!(!is_key_allowed(""));
    }

    #[test]
    fn sensitive_infrastructure_keys_not_in_allowlist() {
        let sensitive = [
            "VEHICLE_SERVICE_HOST",
            "VEHICLE_SERVICE_PORT",
            "TOKEN_PERSIST_PATH",
        ];
        for key in sensitive {
            assert!(
                !is_key_allowed(key),
                "Infrastructure key '{key}' must NOT be in the allowlist"
            );
        }
    }

    #[test]
    fn all_provider_keys_allowed() {
        let provider_keys = [
            "KIA_USERNAME",
            "TOYOTA_PASSWORD",
            "BMW_REGION",
            "MERCEDES_CLIENT_SECRET",
            "STELLANTIS_BRAND",
            "FORD_VIN",
            "ONSTAR_PIN",
            "RIVIAN_OTP_NOTIFY_TYPE",
            "XPENG_PASSWORD",
            "BYD_USERNAME",
            "NIO_PASSWORD",
        ];
        for key in provider_keys {
            assert!(
                is_key_allowed(key),
                "Provider key '{key}' should be allowed"
            );
        }
    }

    #[test]
    fn all_channel_keys_allowed() {
        let channel_keys = [
            "ENABLE_WHATSAPP",
            "ENABLE_TELEGRAM",
            "ENABLE_DISCORD",
            "ENABLE_SLACK",
            "ENABLE_MATRIX",
            "ENABLE_IRC",
            "ENABLE_LARK",
            "ENABLE_EMAIL",
            "ENABLE_WEBHOOK",
            "ENABLE_WHATSAPP_BUSINESS",
            "TELEGRAM_BOT_TOKEN",
            "SLACK_CLIENT_ID",
            "MATRIX_HOMESERVER",
            "IRC_SERVER",
            "EMAIL_IMAP_HOST",
            "WEBHOOK_PORT",
        ];
        for key in channel_keys {
            assert!(is_key_allowed(key), "Channel key '{key}' should be allowed");
        }
    }

    // ── Template parser tests ────────────────────────────────────

    #[test]
    fn parse_simple_template() {
        let content = "# Provider\nVEHICLE_PROVIDER=kia\n# Password\nKIA_PASSWORD=\n";
        let entries = parse_env_template(content);
        assert_eq!(entries.len(), 2);
        assert_eq!(entries[0].key, "VEHICLE_PROVIDER");
        assert_eq!(entries[0].value, "kia");
        assert_eq!(entries[0].comment, "Provider");
        assert_eq!(entries[1].key, "KIA_PASSWORD");
        assert_eq!(entries[1].value, "");
        assert_eq!(entries[1].comment, "Password");
    }

    #[test]
    fn parse_template_blank_lines_clear_comment() {
        let content = "# Comment\n\nKEY=value\n";
        let entries = parse_env_template(content);
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].comment, ""); // blank line cleared the comment
    }

    #[test]
    fn parse_template_empty_input() {
        let entries = parse_env_template("");
        assert!(entries.is_empty());
    }

    #[test]
    fn parse_template_value_with_equals() {
        let content = "KEY=value=with=equals\n";
        let entries = parse_env_template(content);
        assert_eq!(entries[0].value, "value=with=equals");
    }

    // ── Env file update tests ────────────────────────────────────

    #[test]
    fn sensitive_values_written_encrypted() {
        let f = test_fernet();
        let mut entries = HashMap::new();
        entries.insert("KIA_USERNAME".to_string(), "user@test.com".to_string());
        entries.insert("KIA_PASSWORD".to_string(), "secret123".to_string());

        let result = apply_env_entries("", &entries, &f).unwrap();

        assert!(!result.contains("KIA_USERNAME=user@test.com"));
        assert!(!result.contains("KIA_PASSWORD=secret123"));
        assert!(result.contains("KIA_USERNAME_ENCRYPTED="));
        assert!(result.contains("KIA_PASSWORD_ENCRYPTED="));
        assert!(result.contains("# KIA_USERNAME removed — encrypted above"));
        assert!(result.contains("# KIA_PASSWORD removed — encrypted above"));
    }

    #[test]
    fn encrypted_values_are_decryptable() {
        let f = test_fernet();
        let mut entries = HashMap::new();
        entries.insert("KIA_PASSWORD".to_string(), "my-secret-pass".to_string());

        let result = apply_env_entries("", &entries, &f).unwrap();

        let enc_line = result
            .lines()
            .find(|l| l.starts_with("KIA_PASSWORD_ENCRYPTED="))
            .unwrap();
        let token = enc_line.strip_prefix("KIA_PASSWORD_ENCRYPTED=").unwrap();
        let decrypted = f.decrypt(token).unwrap();
        assert_eq!(String::from_utf8(decrypted).unwrap(), "my-secret-pass");
    }

    #[test]
    fn non_sensitive_values_written_plain() {
        let f = test_fernet();
        let mut entries = HashMap::new();
        entries.insert("VEHICLE_PROVIDER".to_string(), "kia".to_string());
        entries.insert("ENABLE_TELEGRAM".to_string(), "true".to_string());

        let result = apply_env_entries("", &entries, &f).unwrap();

        assert!(result.contains("VEHICLE_PROVIDER=kia"));
        assert!(result.contains("ENABLE_TELEGRAM=true"));
        assert!(!result.contains("_ENCRYPTED="));
    }

    #[test]
    fn empty_sensitive_values_written_plain() {
        let f = test_fernet();
        let mut entries = HashMap::new();
        entries.insert("KIA_PASSWORD".to_string(), String::new());

        let result = apply_env_entries("", &entries, &f).unwrap();

        assert!(result.contains("KIA_PASSWORD="));
        assert!(!result.contains("_ENCRYPTED="));
    }

    #[test]
    fn apply_entries_replaces_stale_encrypted() {
        let f = test_fernet();
        let existing = "\
VEHICLE_PROVIDER=kia\n\
# KIA_PASSWORD removed — encrypted above\n\
KIA_PASSWORD_ENCRYPTED=gAAAAABl...\n\
KIA_USERNAME=old@test.com\n\
# KIA_USERNAME removed — encrypted above\n\
KIA_USERNAME_ENCRYPTED=gAAAAABx...\n";

        let mut entries = HashMap::new();
        entries.insert("KIA_USERNAME".to_string(), "new@test.com".to_string());
        entries.insert("KIA_PASSWORD".to_string(), "newpass".to_string());

        let result = apply_env_entries(existing, &entries, &f).unwrap();

        assert!(!result.contains("gAAAAABl"));
        assert!(!result.contains("gAAAAABx"));
        assert!(!result.contains("old@test.com"));
        let enc_user = result
            .lines()
            .find(|l| l.starts_with("KIA_USERNAME_ENCRYPTED="))
            .unwrap()
            .strip_prefix("KIA_USERNAME_ENCRYPTED=")
            .unwrap();
        assert_eq!(
            String::from_utf8(f.decrypt(enc_user).unwrap()).unwrap(),
            "new@test.com"
        );
        assert!(result.contains("VEHICLE_PROVIDER=kia"));
    }

    #[test]
    fn apply_entries_appends_new_key() {
        let f = test_fernet();
        let existing = "VEHICLE_PROVIDER=kia\n";
        let mut entries = HashMap::new();
        entries.insert("ENABLE_DISCORD".to_string(), "true".to_string());

        let result = apply_env_entries(existing, &entries, &f).unwrap();
        assert!(result.contains("VEHICLE_PROVIDER=kia"));
        assert!(result.contains("ENABLE_DISCORD=true"));
    }

    #[test]
    fn apply_entries_rejects_disallowed_key() {
        let f = test_fernet();
        let mut entries = HashMap::new();
        entries.insert("VEHICLE_SERVICE_PORT".to_string(), "9999".to_string());

        let result = apply_env_entries("", &entries, &f);
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("not in the allowed list"));
    }

    #[test]
    fn apply_entries_empty_input() {
        let f = test_fernet();
        let result = apply_env_entries("", &HashMap::new(), &f).unwrap();
        assert_eq!(result, "\n");
    }

    // ── Additional edge case tests ──────────────────────────────

    #[test]
    fn is_sensitive_empty_string() {
        assert!(!is_sensitive(""));
    }

    #[test]
    fn is_sensitive_case_insensitive() {
        assert!(is_sensitive("kia_password"));
        assert!(is_sensitive("Kia_Password"));
        assert!(is_sensitive("kia_username"));
    }

    #[test]
    fn generate_random_hex_length_1() {
        let hex = generate_random_hex(1).unwrap();
        assert_eq!(hex.len(), 2);
        assert!(hex.chars().all(|c| c.is_ascii_hexdigit()));
    }

    #[test]
    fn generate_random_hex_length_128() {
        let hex = generate_random_hex(128).unwrap();
        assert_eq!(hex.len(), 256);
    }

    #[test]
    fn generate_random_hex_zero_rejected() {
        let result = generate_random_hex(0);
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("between 1 and 128"));
    }

    #[test]
    fn generate_random_hex_over_128_rejected() {
        let result = generate_random_hex(129);
        assert!(result.is_err());
    }

    #[test]
    fn parse_template_consecutive_comments() {
        let content = "# First comment\n# Second comment\nKEY=value\n";
        let entries = parse_env_template(content);
        assert_eq!(entries.len(), 1);
        assert_eq!(entries[0].comment, "Second comment");
    }

    #[test]
    fn apply_entries_preserves_ordering() {
        let f = test_fernet();
        let existing = "VEHICLE_PROVIDER=kia\nENABLE_TELEGRAM=true\nDEMO_ENABLED=false\n";
        let mut entries = HashMap::new();
        entries.insert("ENABLE_TELEGRAM".to_string(), "false".to_string());

        let result = apply_env_entries(existing, &entries, &f).unwrap();

        let lines: Vec<&str> = result.lines().collect();
        assert_eq!(lines[0], "VEHICLE_PROVIDER=kia");
        assert_eq!(lines[1], "ENABLE_TELEGRAM=false");
        assert_eq!(lines[2], "DEMO_ENABLED=false");
    }

    // ── env_has_oauth_secret ────────────────────────────────────

    #[test]
    fn env_has_plain_token() {
        assert!(env_has_oauth_secret(
            "OAUTH_ZEROCLAW_CLIENT_SECRET=abc123\nOTHER=val\n"
        ));
    }

    #[test]
    fn env_has_encrypted_token() {
        assert!(env_has_oauth_secret(
            "OAUTH_ZEROCLAW_CLIENT_SECRET_ENCRYPTED=gAAAA...\n"
        ));
    }

    #[test]
    fn env_has_no_token() {
        assert!(!env_has_oauth_secret(
            "VEHICLE_PROVIDER=kia\nDEMO_ENABLED=true\n"
        ));
    }

    #[test]
    fn env_has_empty_token() {
        assert!(!env_has_oauth_secret("OAUTH_ZEROCLAW_CLIENT_SECRET=\n"));
    }

    #[test]
    fn env_has_empty_encrypted_token() {
        assert!(!env_has_oauth_secret(
            "OAUTH_ZEROCLAW_CLIENT_SECRET_ENCRYPTED=\n"
        ));
    }

    #[test]
    fn env_has_token_empty_content() {
        assert!(!env_has_oauth_secret(""));
    }

    // ── find_project_dir_from_cwd ───────────────────────────────

    #[test]
    fn finds_project_root_from_cwd() {
        // cargo test runs from desktop/src-tauri; docker-compose.yml is 2 levels up
        let dir = find_project_dir_from_cwd();
        assert!(dir.is_some());
        assert!(dir.unwrap().join("docker-compose.yml").exists());
    }

    // ── load_or_generate_fernet ─────────────────────────────────

    #[test]
    fn fernet_creates_new_key() {
        let dir = tempfile::tempdir().unwrap();
        let f = load_or_generate_fernet(dir.path()).unwrap();
        assert!(dir.path().join("secrets").join("encryption.key").exists());
        let encrypted = f.encrypt(b"test");
        assert_eq!(f.decrypt(&encrypted).unwrap(), b"test");
    }

    #[test]
    fn fernet_loads_existing_key() {
        let dir = tempfile::tempdir().unwrap();
        let f1 = load_or_generate_fernet(dir.path()).unwrap();
        let f2 = load_or_generate_fernet(dir.path()).unwrap();
        let encrypted = f1.encrypt(b"hello");
        assert_eq!(f2.decrypt(&encrypted).unwrap(), b"hello");
    }

    #[test]
    fn fernet_invalid_key_rejected() {
        let dir = tempfile::tempdir().unwrap();
        let key_path = dir.path().join("secrets").join("encryption.key");
        std::fs::create_dir_all(key_path.parent().unwrap()).unwrap();
        std::fs::write(&key_path, "not-a-valid-fernet-key\n").unwrap();
        let result = load_or_generate_fernet(dir.path());
        assert!(result.is_err());
        assert!(result.err().unwrap().contains("Invalid Fernet key"));
    }
}
