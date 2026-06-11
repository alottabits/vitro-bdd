"""Unit tests for LinuxFrrRouterImpl.get_active_wan_interface.

The Router contract returns ``str | None`` — "no active uplink" is an expected
state, not an error. These exercise the real impl against ``ip route get`` output.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from sdwan_plugin.devices.impls.frr_router import LinuxFrrRouterImpl


def _impl(route_output: str) -> LinuxFrrRouterImpl:
    device = MagicMock()
    device._lan_interface = None
    device._flow_src = None
    device._physical_to_logical = {"eth1": "wan1"}
    device.device_name = "twin"
    device.execute_command.return_value = route_output
    return LinuxFrrRouterImpl(device)


def test_active_wan_returns_logical_label() -> None:
    impl = _impl("8.8.8.8 dev eth1 src 10.0.0.2 uid 1000 \n    cache")
    assert impl.get_active_wan_interface() == "wan1"


def test_active_wan_returns_none_when_unreachable() -> None:
    # No active path (FRR has withdrawn all routes / every uplink down) is an
    # expected state, so the query returns None rather than raising — aligns the
    # twin with the Router contract and the live-MX behaviour.
    impl = _impl("RTNETLINK answers: Network is unreachable")
    assert impl.get_active_wan_interface() is None


def test_active_wan_raises_on_unparseable_output() -> None:
    # A persistent parse-miss (neither a route nor the unreachable marker) is a
    # genuine "couldn't determine" fault — still raised, not collapsed to None.
    impl = _impl("totally unexpected output")
    with pytest.raises(ValueError):
        impl.get_active_wan_interface()
