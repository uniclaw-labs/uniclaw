import { apiFetch } from "./client";

/**
 * WebAuthn step-up assertion for `step_up` policy commands.
 *
 * The backend issues a single-use challenge; the platform authenticator (Touch
 * ID on macOS) signs it via `navigator.credentials.get`, and the serialized
 * assertion is handed back to the approve endpoint as `step_up_proof`.
 */

interface AuthenticationOptions {
  challenge: string;
  rpId?: string;
  timeout?: number;
  userVerification?: UserVerificationRequirement;
  allowCredentials?: {
    id: string;
    type: "public-key";
    transports?: string[];
  }[];
}

function base64urlToBytes(value: string): ArrayBuffer {
  const padded = value.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(padded + "=".repeat((4 - (padded.length % 4)) % 4));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes.buffer;
}

function bytesToBase64url(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1)
    binary += String.fromCharCode(bytes[i]);
  return btoa(binary)
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

/** Returns true when the runtime exposes a usable WebAuthn API. */
export function isWebAuthnAvailable(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.PublicKeyCredential !== "undefined" &&
    typeof navigator !== "undefined" &&
    navigator.credentials != null
  );
}

/**
 * Run the step-up assertion flow and return the serialized proof to embed in an
 * approve request. Throws if WebAuthn is unavailable or the user cancels.
 */
export async function getStepUpProof(token: string): Promise<string> {
  if (!isWebAuthnAvailable()) {
    throw new Error("Biometric step-up is not available on this device.");
  }

  const { options } = await apiFetch<{ options: AuthenticationOptions }>(
    "/webauthn/authenticate/begin",
    { method: "POST", token },
  );

  const publicKey: PublicKeyCredentialRequestOptions = {
    challenge: base64urlToBytes(options.challenge),
    rpId: options.rpId,
    timeout: options.timeout,
    userVerification: options.userVerification ?? "required",
    allowCredentials: (options.allowCredentials ?? []).map((cred) => ({
      id: base64urlToBytes(cred.id),
      type: "public-key",
      transports: cred.transports as AuthenticatorTransport[] | undefined,
    })),
  };

  const credential = (await navigator.credentials.get({
    publicKey,
  })) as PublicKeyCredential | null;
  if (!credential) {
    throw new Error("Biometric verification was cancelled.");
  }

  const response = credential.response as AuthenticatorAssertionResponse;
  return JSON.stringify({
    id: credential.id,
    rawId: bytesToBase64url(credential.rawId),
    type: credential.type,
    response: {
      authenticatorData: bytesToBase64url(response.authenticatorData),
      clientDataJSON: bytesToBase64url(response.clientDataJSON),
      signature: bytesToBase64url(response.signature),
      userHandle: response.userHandle
        ? bytesToBase64url(response.userHandle)
        : null,
    },
  });
}
