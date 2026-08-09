"""Unit-test conftest for SIP telephony step definitions.

Overrides the parent ``pytest_fw/conftest.py`` testbed fixtures with mocks
so step defs can be exercised without bringing the docker compose stack up.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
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
def vt_context() -> SimpleNamespace:
    """Empty attribute bag mimicking ``ContextStorage`` for unit tests."""
    return SimpleNamespace()


@pytest.fixture
def device_manager() -> MagicMock:
    """Mock vitro ``device_manager``. Tests configure look-ups per case."""
    return MagicMock(name="device_manager")


@pytest.fixture
def vitro_config() -> SimpleNamespace:
    """Minimal vitro config — sip_phone_steps does not consume env_config."""
    return SimpleNamespace(env_config={"environment_def": {}})


# ---------------------------------------------------------------------------
# Phone / sipcenter mocks
# ---------------------------------------------------------------------------


def _make_phone(name: str, number: str) -> MagicMock:
    """Build a phone mock with the surface area the step defs touch.

    The step defs reach into ``phone.sip_phone.<method>`` for state checks,
    dial/answer/hangup, MWI, hold/resume, and DTMF. Defaults are set so a
    "happy-path" test passes without per-test reconfiguration; tests override
    return values when they need a specific outcome.

    ``device_name`` is the fixture identifier used by step defs in log /
    assertion messages — populated explicitly here because ``MagicMock(name=...)``
    sets the mock's repr-name, not a ``device_name`` attribute.
    """
    phone = MagicMock(name=name)
    phone.device_name = name

    sip_phone = MagicMock(name=f"{name}.sip_phone")
    # Line identity lives on the SipPhone capability (testprotocols 0.8).
    sip_phone.number = number
    sip_phone.aors = [f"sip:{number}@sipcenter"]
    sip_phone.is_idle.return_value = True
    sip_phone.is_ringing.return_value = False
    sip_phone.is_connected.return_value = False
    sip_phone.wait_for_state.return_value = True
    sip_phone.answer.return_value = True
    sip_phone.has_mwi_indicator.return_value = False
    phone.sip_phone = sip_phone

    return phone


@pytest.fixture
def phone1() -> MagicMock:
    return _make_phone("phone1", "1001")


@pytest.fixture
def phone2() -> MagicMock:
    return _make_phone("phone2", "1002")


@pytest.fixture
def phone3() -> MagicMock:
    return _make_phone("phone3", "1003")


@pytest.fixture
def mock_sipcenter() -> MagicMock:
    """Mock Kamailio sipcenter — exposes ``sip_server`` namespace + execute_command."""
    sipcenter = MagicMock(name="sipcenter")
    sip_server = MagicMock(name="sipcenter.sip_server")
    sip_server.get_status.return_value = "Running"
    sip_server.get_online_users.return_value = ["1001", "1002", "1003"]
    sip_server.get_active_calls.return_value = 1
    sip_server.get_rtpengine_stats.return_value = {"engaged": True}
    sip_server.verify_sip_message.return_value = True
    sip_server.ipv4_addr = "10.0.0.1"
    sip_server.get_voicemail_count.return_value = 0
    sipcenter.sip_server = sip_server
    sipcenter.execute_command.return_value = ""
    return sipcenter


@pytest.fixture
def context_with_phones(
    vt_context: SimpleNamespace,
    phone1: MagicMock,
    phone2: MagicMock,
    phone3: MagicMock,
    mock_sipcenter: MagicMock,
) -> SimpleNamespace:
    """vt_context with phone1/phone2/phone3, sipcenter, and caller/callee roles."""
    vt_context.phone1 = phone1
    vt_context.phone2 = phone2
    vt_context.phone3 = phone3
    vt_context.sipcenter = mock_sipcenter
    vt_context.caller = phone1
    vt_context.callee = phone2
    vt_context.configured_phones = {
        "phone1": ("phone1", phone1),
        "phone2": ("phone2", phone2),
        "phone3": ("phone3", phone3),
    }
    return vt_context


# ---------------------------------------------------------------------------
# Time mocking — keeps polling helpers near-instant
# ---------------------------------------------------------------------------


@pytest.fixture
def fast_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace ``time`` in step defs with a fake that advances quickly.

    ``time.sleep`` is a no-op and ``time.monotonic`` advances 1 s per call,
    so polling loops with multi-second timeouts trip on a few iterations.
    """
    counter: list[float] = [0.0]

    def fake_monotonic() -> float:
        value = counter[0]
        counter[0] += 1.0
        return value

    fake = SimpleNamespace(
        sleep=lambda *_args, **_kwargs: None,
        monotonic=fake_monotonic,
    )
    monkeypatch.setattr("step_defs.sip_phone_steps.time", fake)
