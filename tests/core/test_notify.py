"""Tests for out-of-band write notification dispatch."""

from unittest.mock import MagicMock

from uniclaw.notify import WriteNotificationEvent, WriteNotifier, build_write_notifier


class TestWriteNotifier:
    def test_notify_counts_successes_and_ignores_failures(self):
        ok_backend = MagicMock()
        bad_backend = MagicMock()
        bad_backend.send.side_effect = RuntimeError("boom")

        notifier = WriteNotifier([ok_backend, bad_backend])
        sent = notifier.notify(
            WriteNotificationEvent(
                actor="desktop-test",
                scope="vehicles:write",
                method="POST",
                path="/vehicles/v1/lock",
                token_type="oauth",
                ts=1,
            )
        )

        assert sent == 1
        ok_backend.send.assert_called_once()
        bad_backend.send.assert_called_once()


class TestBuildWriteNotifier:
    def test_empty_env_has_no_backends(self):
        notifier = build_write_notifier({})
        assert len(notifier._backends) == 0

    def test_telegram_backend_selected_when_env_present(self):
        notifier = build_write_notifier(
            {
                "ENABLE_TELEGRAM": "true",
                "TELEGRAM_BOT_TOKEN": "token",
                "TELEGRAM_ALLOWED_USER": "12345",
            }
        )
        names = {type(b).__name__ for b in notifier._backends}
        assert "TelegramNotificationBackend" in names

    def test_desktop_backend_selected_when_webhook_set(self):
        notifier = build_write_notifier({"DESKTOP_NOTIFY_WEBHOOK_URL": "http://localhost:9999"})
        names = {type(b).__name__ for b in notifier._backends}
        assert "DesktopWebhookNotificationBackend" in names
