#!/usr/bin/env python3
"""Local-only monitor for suppressed channel replies in ZeroClaw sessions."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

INSTALL_DIR = Path(os.environ.get("INSTALL_DIR", "."))
RUN_DIR = INSTALL_DIR / "run"
DATA_DIR = INSTALL_DIR / "data"
SESSION_DIR = DATA_DIR / "zeroclaw" / "workspace" / "sessions"
OFFSETS_FILE = RUN_DIR / "channel-suppression.offsets.json"
SUMMARY_FILE = RUN_DIR / "channel-suppression.summary.json"
DEPLOY_MODE = os.environ.get("UNICLAW_DEPLOY_MODE", "local").strip().lower()


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, payload) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    except Exception:
        print(f"channel-suppression-monitor: failed writing {path}", file=sys.stderr)


def _detect_channel(session_name: str) -> str:
    # Expected pattern: <channel>_<chatid>_*.jsonl
    return (session_name.split("_", 1)[0] or "unknown").strip().lower()


def main() -> int:
    if DEPLOY_MODE != "local":
        return 0

    offsets: dict[str, int] = _read_json(OFFSETS_FILE, {})
    summary = _read_json(
        SUMMARY_FILE, {"total_suppressed": 0, "by_channel": {}, "last_updated": None}
    )

    while True:
        try:
            files = sorted(SESSION_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
            changed = False

            for path in files:
                key = str(path)
                size = path.stat().st_size
                offset = int(offsets.get(key, 0))
                if size < offset:
                    offset = 0

                with path.open("r", encoding="utf-8") as f:
                    f.seek(offset)
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue

                        if obj.get("role") != "assistant":
                            continue
                        content = str(obj.get("content", ""))
                        if not content.startswith("[No reply sent:"):
                            continue

                        channel = _detect_channel(path.name)
                        by_channel = summary.setdefault("by_channel", {})
                        by_channel[channel] = int(by_channel.get(channel, 0)) + 1
                        summary["total_suppressed"] = int(summary.get("total_suppressed", 0)) + 1
                        summary["last_updated"] = int(time.time())
                        changed = True

                    offsets[key] = f.tell()

            if changed:
                _write_json(SUMMARY_FILE, summary)
            _write_json(OFFSETS_FILE, offsets)
        except Exception:
            print("channel-suppression-monitor: loop error", file=sys.stderr)

        time.sleep(2)


if __name__ == "__main__":
    raise SystemExit(main())
