"""Unit-test conftest for SDWAN step definitions.

Overrides the parent ``pytest_fw/conftest.py`` testbed fixtures with mocks so
step defs can be exercised without bringing the docker compose stack up.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

# Ensure ``step_defs/`` is importable regardless of pytest invocation cwd.
_PYTEST_FW = Path(__file__).resolve().parent.parent
if str(_PYTEST_FW) not in sys.path:
    sys.path.insert(0, str(_PYTEST_FW))


# ---------------------------------------------------------------------------
# Core fixtures (override real testbed fixtures from parent conftest)
# ---------------------------------------------------------------------------


@pytest.fixture
def bf_context() -> SimpleNamespace:
    """Empty attribute bag mimicking ``ContextStorage`` for unit tests."""
    return SimpleNamespace()


@pytest.fixture
def device_manager() -> MagicMock:
    """Mock palco ``device_manager`` with no devices preconfigured.

    Tests configure ``get_device_by_type`` / ``get_devices_by_type`` per case.
    """
    return MagicMock(name="device_manager")


@pytest.fixture
def palco_config() -> SimpleNamespace:
    """Minimal palco config exposing the impairment presets used by step defs."""
    return SimpleNamespace(
        env_config={
            "environment_def": {
                "impairment_presets": {
                    "pristine": {
                        "latency_ms": 5,
                        "jitter_ms": 1,
                        "loss_percent": 0,
                        "bandwidth_limit_mbps": 1000,
                    },
                    "cable_typical": {
                        "latency_ms": 25,
                        "jitter_ms": 10,
                        "loss_percent": 0.1,
                        "bandwidth_limit_mbps": 100,
                    },
                    "4g_mobile": {
                        "latency_ms": 80,
                        "jitter_ms": 30,
                        "loss_percent": 1,
                        "bandwidth_limit_mbps": 20,
                    },
                    "satellite": {
                        "latency_ms": 600,
                        "jitter_ms": 50,
                        "loss_percent": 2,
                        "bandwidth_limit_mbps": 10,
                    },
                }
            }
        }
    )


# ---------------------------------------------------------------------------
# Device mocks
# ---------------------------------------------------------------------------


def _wan_status(state: str) -> SimpleNamespace:
    return SimpleNamespace(state=state)


@pytest.fixture
def mock_router() -> MagicMock:
    """Mock ``WanEdgeRouter`` template with both WANs UP and wan1 active."""
    router = MagicMock(name="router")
    router.get_wan_interface_status.return_value = {
        "wan1": _wan_status("up"),
        "wan2": _wan_status("up"),
    }
    router.get_active_wan_interface.return_value = "wan1"
    return router


@pytest.fixture
def mock_sdwan(mock_router: MagicMock) -> MagicMock:
    """Mock SDWAN appliance composing router + SLA-monitoring controls."""
    sdwan = MagicMock(name="sdwan_appliance")
    sdwan.routing = mock_router
    sdwan.is_sla_monitoring_active = False
    return sdwan


@pytest.fixture
def mock_tc1() -> MagicMock:
    tc = MagicMock(name="wan1_tc")
    tc.netem = MagicMock(name="wan1_netem")
    return tc


@pytest.fixture
def mock_tc2() -> MagicMock:
    tc = MagicMock(name="wan2_tc")
    tc.netem = MagicMock(name="wan2_netem")
    return tc


@pytest.fixture
def mock_qoe_client() -> MagicMock:
    client = MagicMock(name="lan_qoe_client")
    client.qoe_browser = MagicMock(name="qoe_browser")
    return client


@pytest.fixture
def mock_lan_tg() -> MagicMock:
    tg = MagicMock(name="lan_traffic_gen")
    tg.iperf_generator = MagicMock(name="lan_iperf")
    tg.iperf_generator.server_ip = "10.0.0.10"
    tg.iperf_generator.active_flows = []
    return tg


@pytest.fixture
def mock_north_tg() -> MagicMock:
    tg = MagicMock(name="north_traffic_gen")
    tg.iperf_generator = MagicMock(name="north_iperf")
    tg.iperf_generator.server_ip = "172.16.0.20"
    tg.iperf_generator.active_flows = []
    return tg


@pytest.fixture
def context_with_devices(
    bf_context: SimpleNamespace,
    mock_sdwan: MagicMock,
    mock_tc1: MagicMock,
    mock_tc2: MagicMock,
    mock_qoe_client: MagicMock,
    mock_lan_tg: MagicMock,
    mock_north_tg: MagicMock,
) -> SimpleNamespace:
    """Pre-populated bf_context with the standard SDWAN device set."""
    bf_context.sdwan = mock_sdwan
    bf_context.wan1_tc = mock_tc1
    bf_context.wan2_tc = mock_tc2
    bf_context.lan_client = mock_qoe_client
    bf_context.lan_traffic_gen = mock_lan_tg
    bf_context.north_traffic_gen = mock_north_tg
    return bf_context


# ---------------------------------------------------------------------------
# Time mocking — keeps polling helpers near-instant
# ---------------------------------------------------------------------------


@pytest.fixture
def fast_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace ``time`` in step defs with a fake that advances quickly.

    ``time.sleep`` becomes a no-op and ``time.monotonic`` advances 50 ms per
    call. Loops with poll_ms ≈ 50 ms still execute their body a few times
    before the deadline trips, so internal try/except branches get exercised
    instead of being skipped wholesale (which was the failure mode of an
    aggressively-jumping mock).
    """
    counter: list[float] = [0.0]

    def fake_monotonic() -> float:
        value = counter[0]
        counter[0] += 0.05
        return value

    fake = SimpleNamespace(
        sleep=lambda *_args, **_kwargs: None,
        monotonic=fake_monotonic,
    )
    monkeypatch.setattr("step_defs.sdwan_steps.time", fake)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_qoe_result(**overrides: Any) -> SimpleNamespace:
    """Return a QoE-result-shaped object with sensible defaults."""
    base: dict[str, Any] = {
        "success": True,
        "ttfb_ms": 50.0,
        "load_time_ms": 500.0,
        "startup_time_ms": 1000.0,
        "rebuffer_ratio": 0.0,
        "mos_score": 4.2,
        "protocol": "h2",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def make_traffic_result(**overrides: Any) -> SimpleNamespace:
    """Return a TrafficResult-shaped object with sensible defaults."""
    base: dict[str, Any] = {
        "sent_mbps": 50.0,
        "received_mbps": 48.0,
        "loss_percent": 0.0,
    }
    base.update(overrides)
    return SimpleNamespace(**base)
