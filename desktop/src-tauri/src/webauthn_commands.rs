//! Native Touch ID step-up for sensitive vehicle commands.
//!
//! `touch_id_authenticate` prompts the macOS platform authenticator via
//! `LAContext.evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics)`.
//! On success it generates an HMAC-SHA256 proof token that the vehicle-service
//! backend verifies before issuing a confirm token for the pending intent.
//!
//! Proof format: `touch_id:{ts_bucket}:{hmac_hex}`
//! where `ts_bucket = unix_seconds / 30` and
//! `hmac = HMAC-SHA256(key=desktop_client_secret, msg="{intent_id}:{ts_bucket}")`.
//!
//! The backend accepts ±1 bucket (up to 90 s clock skew) and validates the HMAC
//! with its copy of `OAUTH_DESKTOP_CLIENT_SECRET`, so the proof is cryptographically
//! bound to the specific intent and expires quickly.

use hmac::{Hmac, Mac};
use sha2::Sha256;

type HmacSha256 = Hmac<Sha256>;

/// Compute HMAC-SHA256 of `message` keyed by `key`, returned as a lowercase hex string.
pub(crate) fn hmac_sha256_hex(key: &[u8], message: &[u8]) -> String {
    let mut mac = HmacSha256::new_from_slice(key).expect("HMAC accepts any key length");
    mac.update(message);
    hex::encode(mac.finalize().into_bytes())
}

/// Prompt the macOS platform authenticator (Touch ID / Secure Enclave) and, on
/// success, return a short-lived HMAC proof bound to `intent_id`.
///
/// Returns `Err` if Touch ID is unavailable, the user cancels, or the desktop
/// client secret cannot be read from the project `.env`.
#[tauri::command]
pub async fn touch_id_authenticate(
    app: tauri::AppHandle,
    intent_id: String,
    reason: String,
) -> Result<String, String> {
    // ── 1. Prompt Touch ID (macOS only) ──────────────────────────────────────
    #[cfg(target_os = "macos")]
    native_authenticate(&reason).await?;

    #[cfg(not(target_os = "macos"))]
    return Err("Touch ID is only supported on macOS".to_string());

    // ── 2. Read desktop client secret ─────────────────────────────────────────
    let client_secret = crate::config_commands::read_env_value(&app, "OAUTH_DESKTOP_CLIENT_SECRET")
        .ok_or_else(|| "OAUTH_DESKTOP_CLIENT_SECRET not configured".to_string())?;

    // ── 3. Generate HMAC proof ────────────────────────────────────────────────
    let ts_bucket = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
        / 30;
    let message = format!("{intent_id}:{ts_bucket}");
    let hmac = hmac_sha256_hex(client_secret.as_bytes(), message.as_bytes());
    Ok(format!("touch_id:{ts_bucket}:{hmac}"))
}

/// Prompt the macOS platform authenticator, blocking until the user responds.
#[cfg(target_os = "macos")]
async fn native_authenticate(reason: &str) -> Result<(), String> {
    let reason_owned = reason.to_owned();
    tokio::task::spawn_blocking(move || native_authenticate_blocking(&reason_owned))
        .await
        .map_err(|e| format!("Touch ID task panicked: {e}"))?
}

/// Synchronous wrapper: drives LAContext.evaluatePolicy on a background thread,
/// then waits for the completion block via a channel.
#[cfg(target_os = "macos")]
fn native_authenticate_blocking(reason: &str) -> Result<(), String> {
    use std::sync::mpsc;

    use block2::RcBlock;
    use objc2::runtime::Bool;
    use objc2_foundation::NSString;
    use objc2_local_authentication::{LAContext, LAPolicy};

    let (tx, rx) = mpsc::sync_channel::<Result<(), String>>(1);

    let reply = RcBlock::new(
        move |success: Bool, _error: *mut objc2_foundation::NSError| {
            let result = if success.as_bool() {
                Ok(())
            } else {
                Err("Touch ID was cancelled or is unavailable".to_string())
            };
            let _ = tx.send(result);
        },
    );

    unsafe {
        let ctx = LAContext::new();
        let reason_ns = NSString::from_str(reason);
        ctx.evaluatePolicy_localizedReason_reply(
            LAPolicy::DeviceOwnerAuthenticationWithBiometrics,
            &reason_ns,
            &reply,
        );
    }

    rx.recv()
        .unwrap_or_else(|_| Err("Touch ID completion channel closed unexpectedly".to_string()))
}

// ── Tests ─────────────────────────────────────────────────────────────────────

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hmac_is_deterministic() {
        let a = hmac_sha256_hex(b"secret", b"intent123:12345");
        let b = hmac_sha256_hex(b"secret", b"intent123:12345");
        assert_eq!(a, b);
        assert_eq!(a.len(), 64); // 32 bytes → 64 hex chars
    }

    #[test]
    fn hmac_changes_with_message() {
        let a = hmac_sha256_hex(b"secret", b"intent123:12345");
        let b = hmac_sha256_hex(b"secret", b"intent123:12346");
        assert_ne!(a, b);
    }

    #[test]
    fn hmac_changes_with_key() {
        let a = hmac_sha256_hex(b"secret1", b"intent123:12345");
        let b = hmac_sha256_hex(b"secret2", b"intent123:12345");
        assert_ne!(a, b);
    }

    #[test]
    fn proof_format_is_parseable() {
        let ts_bucket: u64 = 12345;
        let hmac = hmac_sha256_hex(b"mysecret", format!("abc:{ts_bucket}").as_bytes());
        let proof = format!("touch_id:{ts_bucket}:{hmac}");
        let parts: Vec<&str> = proof.splitn(3, ':').collect();
        assert_eq!(parts[0], "touch_id");
        assert_eq!(parts[1], "12345");
        assert_eq!(parts[2].len(), 64);
    }
}
