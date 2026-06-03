"""Tests for the vehicle-write policy engine (uniclaw.policy)."""

import pytest

from uniclaw.policy import (
    POLICY_OWNER_CONFIRM,
    POLICY_STEP_UP,
    PolicyConfig,
    PolicyEngine,
    PolicyRejection,
    baseline_policy,
    policy_satisfies,
)


class TestBaseline:
    def test_owner_confirm_actions(self):
        assert baseline_policy("lock") == POLICY_OWNER_CONFIRM
        assert baseline_policy("climate_start") == POLICY_OWNER_CONFIRM
        assert baseline_policy("charge_stop") == POLICY_OWNER_CONFIRM

    def test_step_up_actions(self):
        assert baseline_policy("unlock") == POLICY_STEP_UP
        assert baseline_policy("charge_limits") == POLICY_STEP_UP

    def test_unknown_action_raises(self):
        with pytest.raises(KeyError):
            baseline_policy("refresh")


class TestPolicySatisfies:
    def test_step_up_satisfies_owner_confirm(self):
        assert policy_satisfies(POLICY_STEP_UP, POLICY_OWNER_CONFIRM)

    def test_owner_confirm_does_not_satisfy_step_up(self):
        assert not policy_satisfies(POLICY_OWNER_CONFIRM, POLICY_STEP_UP)

    def test_equal_satisfies(self):
        assert policy_satisfies(POLICY_OWNER_CONFIRM, POLICY_OWNER_CONFIRM)


class TestDefaultsAllOff:
    def test_no_config_returns_baseline_no_escalation(self):
        engine = PolicyEngine.from_env({})
        d = engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=1000)
        assert d.base_policy == POLICY_OWNER_CONFIRM
        assert d.effective_policy == POLICY_OWNER_CONFIRM
        assert d.auto_approved is False

    def test_no_rate_limit_never_rejects(self):
        engine = PolicyEngine.from_env({})
        for i in range(100):
            engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1000 + i)


class TestAutoApproveWindow:
    def _engine(self):
        return PolicyEngine(PolicyConfig.from_env({"CONFIRM_AUTO_APPROVE_WINDOW_SECONDS": "300"}))

    def test_repeat_within_window_is_auto_approved(self):
        engine = self._engine()
        engine.record_approval(client_id="c", vehicle_id="v", action="lock", now=1000)
        d = engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=1100)
        assert d.auto_approved is True

    def test_repeat_outside_window_not_auto_approved(self):
        engine = self._engine()
        engine.record_approval(client_id="c", vehicle_id="v", action="lock", now=1000)
        d = engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=2000)
        assert d.auto_approved is False

    def test_no_prior_approval_not_auto_approved(self):
        engine = self._engine()
        d = engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=1000)
        assert d.auto_approved is False

    def test_step_up_action_never_auto_approved(self):
        engine = self._engine()
        engine.record_approval(client_id="c", vehicle_id="v", action="unlock", now=1000)
        d = engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1100)
        assert d.auto_approved is False

    def test_window_off_by_default(self):
        engine = PolicyEngine.from_env({})
        engine.record_approval(client_id="c", vehicle_id="v", action="lock", now=1000)
        d = engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=1001)
        assert d.auto_approved is False


class TestRateLimit:
    def _engine(self):
        cfg = '{"unlock": {"max": 2, "window_seconds": 3600}}'
        return PolicyEngine(PolicyConfig.from_env({"POLICY_RATE_LIMITS_JSON": cfg}))

    def test_within_limit_allowed(self):
        engine = self._engine()
        engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1000)
        engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1001)

    def test_over_limit_rejected_with_retry_after(self):
        engine = self._engine()
        engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1000)
        engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1001)
        with pytest.raises(PolicyRejection) as exc:
            engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1002)
        assert exc.value.retry_after is not None and exc.value.retry_after > 0

    def test_window_resets(self):
        engine = self._engine()
        engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1000)
        engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1001)
        engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1000 + 3601)

    def test_unconfigured_action_not_limited(self):
        engine = self._engine()
        for i in range(10):
            engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=1000 + i)


class TestQuietHours:
    def _engine(self, **extra):
        env = {
            "QUIET_HOURS_START": "22:00",
            "QUIET_HOURS_END": "06:00",
            "QUIET_HOURS_TZ": "UTC",
        }
        env.update(extra)
        return PolicyEngine(PolicyConfig.from_env(env))

    def _ts(self, hour):
        # 2024-01-01 is a fixed reference; pick the hour in UTC.
        import calendar

        return calendar.timegm((2024, 1, 1, hour, 0, 0, 0, 0, 0))

    def test_escalates_owner_confirm_to_step_up_during_quiet(self):
        engine = self._engine()
        d = engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=self._ts(23))
        assert d.effective_policy == POLICY_STEP_UP

    def test_no_escalation_outside_quiet(self):
        engine = self._engine()
        d = engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=self._ts(12))
        assert d.effective_policy == POLICY_OWNER_CONFIRM

    def test_off_by_default(self):
        engine = PolicyEngine.from_env({})
        d = engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=self._ts(23))
        assert d.effective_policy == POLICY_OWNER_CONFIRM


class TestGeofence:
    def _engine(self):
        env = {
            "GEOFENCE_HOME_LAT": "37.7749",
            "GEOFENCE_HOME_LON": "-122.4194",
            "GEOFENCE_RADIUS_M": "200",
        }
        return PolicyEngine(PolicyConfig.from_env(env))

    def test_unlock_away_escalates_to_step_up(self):
        engine = self._engine()
        # ~1km north of home
        d = engine.evaluate(
            client_id="c",
            vehicle_id="v",
            action="unlock",
            now=1000,
            location=(37.784, -122.4194),
        )
        assert d.effective_policy == POLICY_STEP_UP

    def test_unlock_at_home_no_extra_escalation(self):
        engine = self._engine()
        d = engine.evaluate(
            client_id="c",
            vehicle_id="v",
            action="unlock",
            now=1000,
            location=(37.7749, -122.4194),
        )
        # unlock baseline is already step_up; confirms geofence does not error at home
        assert d.effective_policy == POLICY_STEP_UP

    def test_no_location_graceful_noop(self):
        engine = self._engine()
        d = engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1000, location=None)
        assert d.effective_policy == POLICY_STEP_UP


class TestFailedCooldown:
    def _engine(self):
        env = {
            "POLICY_FAILED_COOLDOWN_THRESHOLD": "3",
            "POLICY_FAILED_COOLDOWN_WINDOW_SECONDS": "600",
            "POLICY_FAILED_COOLDOWN_DURATION_SECONDS": "900",
        }
        return PolicyEngine(PolicyConfig.from_env(env))

    def test_locks_after_threshold(self):
        engine = self._engine()
        for i in range(3):
            engine.record_failed_confirm(client_id="c", vehicle_id="v", action="lock", now=1000 + i)
        with pytest.raises(PolicyRejection):
            engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=1005)

    def test_cooldown_expires(self):
        engine = self._engine()
        for i in range(3):
            engine.record_failed_confirm(client_id="c", vehicle_id="v", action="lock", now=1000 + i)
        # After the 900s duration, the action is allowed again.
        engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=1000 + 1000)

    def test_off_by_default(self):
        engine = PolicyEngine.from_env({})
        for i in range(10):
            engine.record_failed_confirm(client_id="c", vehicle_id="v", action="lock", now=1000 + i)
        engine.evaluate(client_id="c", vehicle_id="v", action="lock", now=1100)


class TestEscalationOnly:
    def test_quiet_hours_does_not_loosen_step_up(self):
        engine = PolicyEngine(
            PolicyConfig.from_env(
                {
                    "QUIET_HOURS_START": "00:00",
                    "QUIET_HOURS_END": "23:59",
                    "QUIET_HOURS_TZ": "UTC",
                }
            )
        )
        d = engine.evaluate(client_id="c", vehicle_id="v", action="unlock", now=1000)
        assert d.effective_policy == POLICY_STEP_UP
