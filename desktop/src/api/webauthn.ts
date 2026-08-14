import { ApiError, apiFetch } from "./client";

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

interface RegistrationOptions {
  challenge: string;
  rp: { id?: string; name: string };
  user: { id: string; name: string; displayName: string };
  pubKeyCredParams: { type: "public-key"; alg: number }[];
  timeout?: number;
  authenticatorSelection?: AuthenticatorSelectionCriteria;
  attestation?: AttestationConveyancePreference;
  excludeCredentials?: { id: string; type: "public-key" }[];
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
 * Register a platform authenticator (Touch ID) for the first time.
 * Called automatically by getStepUpProof when no credential exists yet.
 */
async function registerWebAuthn(token: string): Promise<void> {
  const { options: optionsRaw } = await apiFetch<{ options: string }>(
    "/webauthn/register/begin",
    { method: "POST", token },
  );
  const options: RegistrationOptions =
    typeof optionsRaw === "string" ? (JSON.parse(optionsRaw) as RegistrationOptions) : optionsRaw;

  const publicKey: PublicKeyCredentialCreationOptions = {
    challenge: base64urlToBytes(options.challenge),
    rp: options.rp,
    user: {
      id: base64urlToBytes(options.user.id),
      name: options.user.name,
      displayName: options.user.displayName,
    },
    pubKeyCredParams: options.pubKeyCredParams,
    timeout: options.timeout,
    authenticatorSelection: options.authenticatorSelection,
    attestation: options.attestation ?? "none",
    excludeCredentials: (options.excludeCredentials ?? []).map((c) => ({
      id: base64urlToBytes(c.id),
      type: "public-key",
    })),
  };

  const credential = (await navigator.credentials.create({
    publicKey,
  })) as PublicKeyCredential | null;
  if (!credential) {
    throw new Error("Touch ID registration was cancelled.");
  }

  const response = credential.response as AuthenticatorAttestationResponse;
  await apiFetch("/webauthn/register/finish", {
    method: "POST",
    token,
    body: {
      credential: JSON.stringify({
        id: credential.id,
        rawId: bytesToBase64url(credential.rawId),
        type: credential.type,
        response: {
          clientDataJSON: bytesToBase64url(response.clientDataJSON),
          attestationObject: bytesToBase64url(response.attestationObject),
        },
      }),
    },
  });
}

/**
 * Run the step-up assertion flow and return the serialized proof to embed in an
 * approve request. If no credential is registered yet, registers one first
 * (prompts Touch ID), then proceeds with authentication.
 * Throws if WebAuthn is unavailable or the user cancels.
 */
export async function getStepUpProof(token: string): Promise<string> {
  if (!isWebAuthnAvailable()) {
    throw new Error("Biometric step-up is not available on this device.");
  }

  const parseAuthOptions = (raw: string | AuthenticationOptions): AuthenticationOptions =>
    typeof raw === "string" ? (JSON.parse(raw) as AuthenticationOptions) : raw;

  let authOptions: AuthenticationOptions;
  try {
    const resp = await apiFetch<{ options: string }>(
      "/webauthn/authenticate/begin",
      { method: "POST", token },
    );
    authOptions = parseAuthOptions(resp.options);
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) {
      // No credential registered yet — register Touch ID first, then retry.
      await registerWebAuthn(token);
      const resp = await apiFetch<{ options: string }>(
        "/webauthn/authenticate/begin",
        { method: "POST", token },
      );
      authOptions = parseAuthOptions(resp.options);
    } else {
      throw e;
    }
  }

  const { options } = { options: authOptions };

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
