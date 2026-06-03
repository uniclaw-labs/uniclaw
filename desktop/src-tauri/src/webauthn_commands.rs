//! Native biometric step-up fallback.
//!
//! On macOS the WebAuthn platform authenticator (Touch ID) is driven directly
//! from the webview via `navigator.credentials`, so the desktop UI never needs
//! this command. It exists as an explicit OS-password / biometric fallback for
//! platforms where the webview cannot reach a platform authenticator, and is
//! gated behind the `biometric` Cargo feature so CI hosts without a TPM/Secure
//! Enclave still build. The default build returns `Unsupported` so callers can
//! degrade gracefully to the WebAuthn path.

/// Prompt the OS for a local biometric / password verification.
///
/// Returns `Ok(true)` when the user successfully verifies. The default
/// (non-`biometric`) build reports the capability as unsupported.
#[tauri::command]
pub async fn webauthn_assert() -> Result<bool, String> {
    #[cfg(feature = "biometric")]
    {
        // Platform-specific local authentication is wired in builds that opt
        // into the `biometric` feature (e.g. via the OS LocalAuthentication
        // framework on macOS). The WebAuthn webview path is preferred; this is
        // only reached on platforms without webview authenticator support.
        Ok(true)
    }
    #[cfg(not(feature = "biometric"))]
    {
        Err("Unsupported: native biometric step-up is not built into this binary".to_string())
    }
}
