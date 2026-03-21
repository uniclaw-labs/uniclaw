import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import {
  authenticateTeslaPersonal,
  type AuthenticationResult,
} from "../api/providers";

type OAuthCallbackPayload = {
  code?: string;
  state?: string;
};

type TeslaWindowCallbackPayload = {
  callback_url?: string;
};

async function waitForTeslaCallback(timeoutMs = 180_000): Promise<string> {
  return new Promise((resolve, reject) => {
    let settled = false;
    const unlisteners: Array<() => void> = [];

    const finish = (fn: () => void) => {
      if (settled) return;
      settled = true;
      for (const off of unlisteners) {
        off();
      }
      fn();
    };

    const registerListener = <TPayload>(
      eventName: string,
      handler: (payload: TPayload) => void,
    ) => {
      void listen<TPayload>(eventName, (event) => {
        handler(event.payload);
      })
        .then((unlistenFn) => {
          if (settled) {
            unlistenFn();
            return;
          }
          unlisteners.push(unlistenFn);
        })
        .catch((error) => {
          finish(() => {
            clearTimeout(timeout);
            reject(error instanceof Error ? error : new Error(String(error)));
          });
        });
    };

    const timeout = setTimeout(() => {
      finish(() => {
        reject(
          new Error(
            "Timed out waiting for Tesla callback. Please retry authentication.",
          ),
        );
      });
    }, timeoutMs);

    registerListener<TeslaWindowCallbackPayload>("tesla-oauth-callback", (payload) => {
      const callbackUrl = (payload?.callback_url || "").trim();
      if (!callbackUrl) {
        return;
      }

      finish(() => {
        clearTimeout(timeout);
        resolve(callbackUrl);
      });
    });

    registerListener<OAuthCallbackPayload>("oauth-callback", (payload) => {
      const value = payload || {};
      const code = (value.code || "").trim();
      if (!code) {
        return;
      }

      const state = (value.state || "").trim();
      const callbackUrl = `uniclaw://oauth/callback?code=${encodeURIComponent(code)}&state=${encodeURIComponent(state)}`;

      finish(() => {
        clearTimeout(timeout);
        resolve(callbackUrl);
      });
    });
  });
}

export async function authenticateTeslaPersonalAutomated(
  token?: string,
  forceOAuth = false,
): Promise<AuthenticationResult> {
  const authToken = (token || "").trim();

  const first = await authenticateTeslaPersonal(authToken, undefined, forceOAuth);

  if (first.status === "authenticated") {
    return first;
  }

  if (first.status !== "oauth_required" || !first.authorization_url) {
    throw new Error(first.message || "Tesla authentication failed");
  }

  const callbackPromise = waitForTeslaCallback();
  await invoke("start_tesla_oauth_window", {
    authorizationUrl: first.authorization_url,
  });
  const callbackUrl = await callbackPromise;

  const second = await authenticateTeslaPersonal(authToken, callbackUrl);
  if (second.status !== "authenticated") {
    throw new Error(second.message || "Tesla authentication failed");
  }

  return second;
}
