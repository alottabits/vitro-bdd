"""Unit tests for AcsRebootDeviceLifecycle."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from cpe_plugin.devices.impls import lifecycle
from cpe_plugin.devices.impls.lifecycle import AcsRebootDeviceLifecycle
from testprotocols.models.tr069 import CpeConnectionStatus


def _status(last_boot: datetime | None) -> CpeConnectionStatus:
    return CpeConnectionStatus(online=True, last_boot_time=last_boot)


def _device_with_acs(cpe_id: str = "cpe123"):
    device = MagicMock()
    device.device_name = "cpe"
    device.tr069_client.get_id.return_value = cpe_id
    acs = MagicMock()
    device._acs = acs
    return device, acs


class TestReset:
    def test_captures_baseline_before_issuing_reboot(self, monkeypatch):
        """The baseline timestamp must be set BEFORE the reboot command
        is sent — otherwise a fast Boot Inform that beats the timestamp
        capture could be mistaken for a stale record."""
        device, _ = _device_with_acs()
        order: list[str] = []
        fixed_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        monkeypatch.setattr(
            lifecycle,
            "datetime",
            type(
                "FakeDT",
                (),
                {
                    "now": staticmethod(
                        lambda *_a, **_k: order.append("now") or fixed_now
                    )
                },
            ),
        )
        device.execute_command.side_effect = lambda *_a, **_k: order.append("reboot")

        lc = AcsRebootDeviceLifecycle(device)
        lc.reset()

        # ``now()`` must have been called BEFORE the reboot command went out.
        assert order == ["now", "reboot"], (
            f"expected baseline before reboot, got: {order}"
        )
        assert lc._reboot_issued_at == fixed_now

    def test_passes_reboot_command_to_device(self):
        device, _ = _device_with_acs()

        AcsRebootDeviceLifecycle(device).reset()

        device.execute_command.assert_called_once_with("reboot")


class TestWaitForBoot:
    def _make_lc_after_reset(self, monkeypatch, fixed_now):
        device, acs = _device_with_acs()
        monkeypatch.setattr(
            lifecycle,
            "datetime",
            type("FakeDT", (), {"now": staticmethod(lambda *_a, **_k: fixed_now)}),
        )
        # Don't actually sleep during tests.
        monkeypatch.setattr(lifecycle.time, "sleep", lambda *_a, **_k: None)
        monkeypatch.setattr(lifecycle, "_REBOOT_SETTLE_S", 0)
        monkeypatch.setattr(lifecycle, "_ACS_REG_POLL_S", 0)
        lc = AcsRebootDeviceLifecycle(device)
        lc.reset()
        return lc, device, acs

    def test_returns_when_last_boot_time_postdates_baseline(self, monkeypatch):
        fixed_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        lc, _, acs = self._make_lc_after_reset(monkeypatch, fixed_now)
        # Two stale polls, then a fresh one.
        acs.tr069_server.get_cpe_connection_status.side_effect = [
            _status(fixed_now - timedelta(minutes=30)),
            _status(fixed_now - timedelta(minutes=30)),
            _status(fixed_now + timedelta(seconds=60)),
        ]

        lc.wait_for_boot(timeout_s=10)

        assert acs.tr069_server.get_cpe_connection_status.call_count == 3

    def test_raises_timeout_when_only_stale_records_arrive(self, monkeypatch):
        fixed_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        lc, _, acs = self._make_lc_after_reset(monkeypatch, fixed_now)
        acs.tr069_server.get_cpe_connection_status.return_value = _status(
            fixed_now - timedelta(minutes=30)
        )

        with pytest.raises(TimeoutError, match="post-reboot Boot Inform"):
            lc.wait_for_boot(timeout_s=0.01)

    def test_handles_none_last_boot_time_as_not_yet_arrived(self, monkeypatch):
        """A first-time CPE has ``last_boot_time=None`` until it informs
        for the first time. That null must not be treated as success."""
        fixed_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        lc, _, acs = self._make_lc_after_reset(monkeypatch, fixed_now)
        acs.tr069_server.get_cpe_connection_status.side_effect = [
            _status(None),
            _status(None),
            _status(fixed_now + timedelta(seconds=45)),
        ]

        lc.wait_for_boot(timeout_s=10)

        assert acs.tr069_server.get_cpe_connection_status.call_count == 3

    def test_swallows_acs_errors_and_keeps_polling(self, monkeypatch):
        """A transient ACS query failure should not abort the wait —
        the ACS may still be coming up itself."""
        fixed_now = datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc)
        lc, _, acs = self._make_lc_after_reset(monkeypatch, fixed_now)
        acs.tr069_server.get_cpe_connection_status.side_effect = [
            ConnectionError("ACS not ready"),
            _status(fixed_now + timedelta(seconds=30)),
        ]

        lc.wait_for_boot(timeout_s=10)

        assert acs.tr069_server.get_cpe_connection_status.call_count == 2

    def test_raises_when_called_without_prior_reset(self, monkeypatch):
        device, _ = _device_with_acs()
        lc = AcsRebootDeviceLifecycle(device)

        with pytest.raises(RuntimeError, match="without a prior reset"):
            lc.wait_for_boot()

    def test_raises_when_no_acs_attached(self, monkeypatch):
        device, _ = _device_with_acs()
        device._acs = None
        monkeypatch.setattr(
            lifecycle,
            "datetime",
            type(
                "FakeDT",
                (),
                {
                    "now": staticmethod(
                        lambda *_a, **_k: datetime(
                            2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc
                        )
                    )
                },
            ),
        )

        lc = AcsRebootDeviceLifecycle(device)
        lc.reset()

        with pytest.raises(RuntimeError, match="no ACS attached"):
            lc.wait_for_boot()

    def test_compares_against_baseline_from_most_recent_reset(self, monkeypatch):
        """If ``reset()`` is called a second time, ``wait_for_boot()``
        must compare against the *new* baseline — otherwise a stale
        Boot Inform from after the first reset (but before the second)
        could be mistaken as confirming the second reboot."""
        device, acs = _device_with_acs()
        timestamps = iter(
            [
                datetime(2026, 5, 26, 12, 0, 0, tzinfo=timezone.utc),
                datetime(2026, 5, 26, 12, 5, 0, tzinfo=timezone.utc),
            ]
        )
        monkeypatch.setattr(
            lifecycle,
            "datetime",
            type(
                "FakeDT", (), {"now": staticmethod(lambda *_a, **_k: next(timestamps))}
            ),
        )
        monkeypatch.setattr(lifecycle.time, "sleep", lambda *_a, **_k: None)
        monkeypatch.setattr(lifecycle, "_REBOOT_SETTLE_S", 0)
        monkeypatch.setattr(lifecycle, "_ACS_REG_POLL_S", 0)

        lc = AcsRebootDeviceLifecycle(device)
        lc.reset()  # baseline = 12:00
        lc.reset()  # baseline now = 12:05

        # A boot inform at 12:02 postdates the FIRST reset but predates
        # the second — must NOT count as success.
        acs.tr069_server.get_cpe_connection_status.side_effect = [
            _status(datetime(2026, 5, 26, 12, 2, 0, tzinfo=timezone.utc)),
            _status(datetime(2026, 5, 26, 12, 6, 0, tzinfo=timezone.utc)),
        ]

        lc.wait_for_boot(timeout_s=10)
        # Two polls — the first (12:02) was correctly rejected as stale.
        assert acs.tr069_server.get_cpe_connection_status.call_count == 2


class TestOutOfScopeMethods:
    """The lifecycle impl explicitly rejects out-of-scope operations
    rather than silently returning success."""

    def test_verify_cpe_is_booting_raises(self):
        with pytest.raises(NotImplementedError, match="out of cpe-gateway scope"):
            AcsRebootDeviceLifecycle(MagicMock()).verify_cpe_is_booting()

    def test_factory_reset_raises(self):
        with pytest.raises(NotImplementedError, match="out of cpe-gateway scope"):
            AcsRebootDeviceLifecycle(MagicMock()).factory_reset()

    def test_finalize_boot_raises(self):
        with pytest.raises(NotImplementedError, match="out of cpe-gateway scope"):
            AcsRebootDeviceLifecycle(MagicMock()).finalize_boot()
