---
description: "Use when writing or reviewing desktop TypeScript/React or Rust/Tauri code. Covers authStore patterns, SetupWizard step flow, vitest conventions, and Tauri command gotchas."
applyTo: "desktop/**"
---

# Desktop (Tauri + React) Guidelines

## Auth Flow

The desktop authenticates against the vehicle service using OAuth2 client credentials.

**Never** call `authenticate(clientId, clientSecret)` directly from components or effects.
Always use `refreshFromStoredCredentials()` which loads credentials from the Tauri store,
decrypts the secret, and calls the OAuth token endpoint:

```typescript
// ✅ correct — used in App.tsx useEffect and Dashboard retry button
await useAuthStore.getState().refreshFromStoredCredentials();

// ❌ wrong — bypasses credential storage
await useAuthStore.getState().authenticate("desktop", rawSecret);
```

## Tauri Store Access

Credentials are stored in `app-state.json` via `@tauri-apps/plugin-store`.
The `oauth_client_secret` value is Fernet-encrypted; always decrypt before use:

```typescript
const store = await load("app-state.json");
const clientSecret = await store.get<string>("oauth_client_secret");
const decrypted = await invoke<string>("decrypt_store_value", { token: clientSecret });
```

## SetupWizard Step Order

The wizard starts on `deploy_mode`, **not** `docker`.

Step sequence: `deploy_mode` → `docker` → `provider` → `provider_creds` → `channels`
→ `channel_creds` → `ai` → `launch`

When `deployMode === "local"`, the wizard skips the `docker` step entirely.

## Vitest Test Conventions

**Navigation helpers must navigate through `deploy_mode` first:**

```typescript
async function goToDockerStep(user) {
  await user.click(screen.getByRole("button", { name: /continue/i }));
}
async function goToProviderStep(user) {
  await goToDockerStep(user);                              // deploy_mode → docker
  await user.click(screen.getByRole("button", { name: /next/i }));  // docker → provider
}
```

**Auth store mocking**: mock `refreshFromStoredCredentials`, not `authenticate`:

```typescript
useAuthStore.setState({
  refreshFromStoredCredentials: vi.fn().mockResolvedValue(true),
  ...
});
```

**Health check loop**: the component polls up to 90 times (90 × 2 s = 3 min).
Advance fake timers 90 iterations when testing timeout paths:

```typescript
for (let i = 0; i < 90; i++) {
  await act(async () => { await vi.advanceTimersByTimeAsync(2100); });
}
```

**Multiple elements with the same text**: the sidebar lists step labels ("Docker", "Provider",
etc.) alongside the main content. Use `getAllByText()` or scope queries when ambiguity exists.

## Rust / Tauri Backend

**`tauri::generate_context!()`** reads `tauri.conf.json` at compile time and verifies
`frontendDist` (`../dist`) exists. Before any `cargo test` or `cargo llvm-cov` run:

```bash
mkdir -p dist   # inside desktop/
```

**Coverage**: `cargo llvm-cov` with `--ignore-filename-regex='(tray|lib|main|_commands)\.rs'`
to exclude generated/entrypoint code from coverage metrics.

## TypeScript Compile Strictness

`tsconfig.json` has `noUnusedLocals: true` / `noUnusedParameters: true`.
Remove unused imports immediately — they cause TS6133 errors that fail the CI
TypeScript check step, which in turn skips `npm run build`, leaving `dist/` absent
and causing the Rust coverage step to panic.
