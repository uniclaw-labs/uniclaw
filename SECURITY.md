# Security Policy

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Please report security issues by emailing the maintainers directly (see the email in the repository's primary commit history). Include:

- A clear description of the vulnerability
- Steps to reproduce or a proof-of-concept
- The impact you believe it has (e.g. credential exposure, unauthorized vehicle access)
- Any suggested fix if you have one

You will receive an acknowledgement within 48 hours and a resolution timeline within 7 days. Critical issues (remote code execution, credential exfiltration, or unauthorized vehicle control) will be patched and released with priority.

---

> **Design reference:** For the full defense-in-depth architecture — threat model,
> layered controls, the per-action confirmation flow, and the optional mTLS design —
> see [docs/security-design.md](docs/security-design.md).

---

## Security Model

UniClaw acts as a **personal API gateway** between messaging channels (Telegram, Discord, Slack, WhatsApp) and vehicle provider accounts. The security model is built around three principles:

1. **Secrets are encrypted on disk, but not protected against host compromise.** All credentials are Fernet-encrypted (AES-128-CBC + HMAC-SHA256) in `.env` and channel-token files; the key lives next to them at `secrets/encryption.key`. This defends against accidentally sharing just the `.env` file, against backup leakage when `secrets/` is excluded, and against casual `grep` of disk images — it does **not** defend against an attacker who gains read access to the host user's files (they get both the key and the ciphertext). Plaintext values exist transiently in process memory.
2. **Every request must be authenticated.** The vehicle API requires a short-lived JWT or a legacy HMAC token. Channel messages are validated by provider-specific verification (Telegram `secret_token`, Slack request signing, Discord Ed25519, SMS HMAC).
3. **Least privilege by default.** The service binds to loopback only (`127.0.0.1:8100`). Runtime directories and secret files are owner-readable only (mode `700`/`600`). The Docker container runs non-root with `no-new-privileges` and all capabilities dropped.

---

## What Is Protected

| Asset | Protection |
|---|---|
| Vehicle provider credentials | Fernet-encrypted in `.env`; decrypted into memory only at startup |
| API token / JWT signing key | Fernet-encrypted; random 256-bit value generated at install |
| OAuth client secrets | bcrypt-hashed (12 rounds); never stored plaintext |
| Channel bot tokens | Fernet-encrypted; written to disk at mode `600` |
| Session files | Owner-readable only (`data/`, `secrets/` at mode `700`) |
| Log files | Owner-readable only (`logs/` at mode `700`); no credential values logged |
| Tesla account email | Not written to logs; exists only in `.env` and TeslaPy cache |

---

## Threat Boundaries

**In scope** — issues we consider security vulnerabilities:

- Unauthorized vehicle commands (lock/unlock/climate/charge) without authentication
- Credential exfiltration (bot tokens, provider passwords, API keys)
- Bypassing channel identity verification (sending commands as another user)
- Binding to network interfaces beyond loopback in local mode without explicit opt-in
- Injection attacks (shell injection via `.env` key names, prompt injection into ZeroClaw commands)
- OAuth CSRF or token replay attacks

**Out of scope** — accepted risk / known limitations:

- Physical access to the host machine (if an attacker has `root` or your user account, protections are defeated by design)
- Third-party vehicle provider API security (TeslaPy, bimmer-connected, etc. — report upstream)
- ZeroClaw binary supply-chain (pinned by commit hash; review `Dockerfile` or `install-local.sh` before bumping)
- Denial of service against the vehicle API itself (rate limits via slowapi are best-effort)

---

## Security Hardening Checklist

See [docs/security-release-gates.md](docs/security-release-gates.md) for the full pre-release gate checklist.

Key automated checks run in CI on every push:

| Check | Tool | Threshold |
|---|---|---|
| Python dependency CVEs | `pip-audit` | Fail on non-waived findings |
| Python static analysis | `bandit -ll` | Fail on medium/high severity |
| Rust advisory scan | `cargo audit` | Fail on non-waived findings |
| Secret leak scan | `gitleaks` | Fail on any detected secret |
| JS dependency audit | `npm audit` | Informational (see waivers) |

Accepted waivers (with owner and review deadline) are tracked in [security/ci-waivers.json](security/ci-waivers.json).

---

## Encryption Details

Secrets are encrypted with the Python [`cryptography`](https://cryptography.io) library's Fernet implementation:

- **Algorithm:** AES-128-CBC with PKCS7 padding + HMAC-SHA256 for authentication
- **Key storage:** `secrets/encryption.key` (base64url-encoded 32-byte key)
- **Key generation:** `os.urandom(32)` at install time via `cryptography.fernet.Fernet.generate_key()`
- **Rotation:** `python -m uniclaw.rotate_key` — re-encrypts all values with a new key without touching plaintext
- **Idempotency:** `python -m uniclaw.encrypt` is safe to run repeatedly; already-encrypted `KEY_ENCRYPTED=gAAAAAB...` values are skipped

In Docker mode, `encrypt-decrypt` runs on every `compose up`. In local mode, `bin/start` runs `uniclaw.encrypt` before sourcing `.env`.

**Note on the threat model.** Because the encryption key (`secrets/encryption.key`) is co-located with the ciphertext (`.env`, `channel_tokens.env`) on the same filesystem and owned by the same UID, this layer is **not** at-rest encryption in the sense that disk-level encryption (LUKS/FileVault) or an HSM-backed KMS provides. An attacker with shell access as the service user gets both. The encryption layer raises the bar against: misplaced backups that include `.env` but exclude `secrets/`, screenshots/paste of `.env`, accidental git commits of `.env`, and casual disk-image inspection. For higher assurance, store `secrets/encryption.key` on a separate encrypted volume mounted at runtime, or replace the Fernet layer with a KMS-backed envelope-encryption scheme.

---

## Local Mode Security Notes

Running without Docker (`install-local.sh`) has equivalent security properties to Docker mode with the following differences:

- **No container namespace isolation.** The process runs as your user account. Compromising the process is equivalent to compromising your shell session.
- **No Docker network isolation.** The service binds to `127.0.0.1` — wildcard binds (`0.0.0.0`) are explicitly rejected with a startup error.
- **Systemd/launchd service** (optional): created automatically by the installer; runs as your user, not root.

---

## Supported Versions

UniClaw is a single-branch project. Only the latest commit on `main` is actively supported. There are no LTS branches.
