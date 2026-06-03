# Automated secret rotation

These templates schedule periodic OAuth secret rotation by calling the
`uniclaw.rotate_key` CLI inside the existing `encrypt-decrypt` compose service
(which already mounts `.env` and `secrets/`). The scheduler is a thin
orchestrator: it runs one command on a timer and then restarts the vehicle
service so the new secret takes effect.

What gets rotated:

- **JWT signing secret** (`--jwt-secret`): invalidates every live access token
  on restart; clients re-mint automatically via client-credentials. Safe to
  automate on a frequent cadence.
- **Client secrets** (`--client-secret <name>`): rotates one client's secret.
  The new value must also be delivered to that client, so this is **not**
  scheduled by default — run it manually:

  ```bash
  docker compose run --rm encrypt-decrypt \
      python -m uniclaw.rotate_key --client-secret zeroclaw
  ```

Both templates assume the project lives at `/opt/uniclaw`. Adjust the paths and
the `docker` binary location to match your host before installing.

## macOS (launchd)

```bash
cp com.uniclaw.secret-rotation.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.uniclaw.secret-rotation.plist
```

The provided plist rotates the JWT secret weekly (Sunday 03:00).

## Linux (systemd)

```bash
sudo cp uniclaw-secret-rotation.service uniclaw-secret-rotation.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now uniclaw-secret-rotation.timer
```

The timer fires weekly; the service rotates the JWT secret and restarts the
vehicle service. Inspect upcoming runs with `systemctl list-timers`.
