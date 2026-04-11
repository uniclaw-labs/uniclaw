# Security Release Gates (Phase 2)

Use this checklist as a mandatory go/no-go gate before tagging a production release.

## Gate A: Dependency and Supply Chain

- [ ] Python dependencies scanned with `python3 -m pip_audit -r requirements.txt -f json`.
- [ ] JavaScript dependencies scanned with `cd desktop && npm audit --json`.
- [ ] Rust advisories scanned with `cd desktop/src-tauri && cargo audit --json`.
- [ ] ZeroClaw source commit is pinned in `Dockerfile` and reviewed before bumping `ZEROCLAW_COMMIT`.
- [ ] Any remaining CVEs are documented with exploitability and compensating controls.

## Gate B: Network Exposure and Runtime Hardening

- [ ] `docker compose config` confirms services bind to loopback on host-published ports unless explicitly required.
- [ ] Container services run as non-root where feasible.
- [ ] `no-new-privileges` and `cap_drop: [ALL]` remain set for app services.
- [ ] Secrets are not mounted read-write unless required.

## Gate C: Authentication and Authorization

- [ ] OAuth token issuance and scope checks pass tests.
- [ ] Legacy token behavior remains restricted to read-only scopes.
- [ ] Channel OAuth callback CSRF state validation is enabled for code-exchange flows.
- [ ] Token persistence files are owner-readable only.

## Gate D: Desktop Least Privilege

- [ ] Tauri capabilities include only required permissions.
- [ ] Unused plugins are not initialized at runtime.
- [ ] CSP in `desktop/src-tauri/tauri.conf.json` allows only required origins.

## Gate E: Secrets and Logging Hygiene

- [ ] Secret-pattern scan run across the repository before release.
- [ ] No plaintext credentials committed in source, docs, or examples.
- [ ] Error logs do not print raw secrets or full credential payloads.

## Gate F: Linux Production Risk Acceptance

- [ ] Linux desktop dependency warnings (including unmaintained GTK3 ecosystem crates) are reviewed.
- [ ] If unmaintained crates remain, a signed risk acceptance is recorded with owner and expiration date.
- [ ] Migration plan to supported stack versions is tracked with target milestone.

## Gate G: Evidence Archive

- [ ] Store scanner outputs in release artifacts or CI logs.
- [ ] Record security sign-off approver and date.
- [ ] Document blocked items and follow-up issue links.
