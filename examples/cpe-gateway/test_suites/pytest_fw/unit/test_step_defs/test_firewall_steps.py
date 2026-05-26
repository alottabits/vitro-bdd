"""Unit tests for firewall_steps step definitions.

Devices and vt_context are mocked with plain ``MagicMock`` /
``SimpleNamespace`` per the project's mocking convention
(architecture-overview.md §8). Each step is exercised through its typed
protocol surface — no test reaches into ``device.config`` or
``execute_command``.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from step_defs.firewall_steps import (
    cpe_denies_connection,
    cpe_factory_default_state,
    discover_devices_by_location,
    get_cpe,
    get_device_by_role,
    get_endpoint_by_role,
    role_http_gets_target,
    role_probes_cpe_wan_port,
    role_probes_cpe_wan_port_within,
    target_is_reachable,
)


# ============================================================================
# Helpers / fixtures
# ============================================================================


def _make_typed_device(name: str) -> Any:
    """Build a MagicMock with the protocol surface step defs touch."""
    device = MagicMock()
    device.device_name = name
    return device


# ============================================================================
# get_device_by_role
# ============================================================================


class TestGetDeviceByRole:
    def test_returns_bound_device(self):
        device = _make_typed_device("wandevice1")
        ctx = SimpleNamespace(wan_server=device)

        assert get_device_by_role(ctx, "wan_server") is device

    def test_raises_when_role_unbound(self):
        ctx = SimpleNamespace()

        with pytest.raises(ValueError, match="wan_server"):
            get_device_by_role(ctx, "wan_server")


class TestGetCpe:
    def test_returns_bound_cpe(self):
        cpe = _make_typed_device("cpe")
        ctx = SimpleNamespace(cpe=cpe)

        assert get_cpe(ctx) is cpe

    def test_raises_when_cpe_unbound(self):
        ctx = SimpleNamespace()

        with pytest.raises(ValueError, match="cpe"):
            get_cpe(ctx)


class TestGetEndpointByRole:
    def test_returns_bound_endpoint(self):
        device = _make_typed_device("wandevice1")
        ctx = SimpleNamespace(wan_server=device)

        assert get_endpoint_by_role(ctx, "wan_server") is device

    def test_raises_when_role_unbound(self):
        ctx = SimpleNamespace()

        with pytest.raises(ValueError, match="wan_server"):
            get_endpoint_by_role(ctx, "wan_server")


# ============================================================================
# cpe_factory_default_state
# ============================================================================


class TestCpeFactoryDefaultState:
    def test_resets_firewall_and_binds_cpe_on_context(self):
        cpe = MagicMock()
        dm = MagicMock()
        dm.get_device_by_type.return_value = cpe
        ctx = SimpleNamespace()

        with patch("step_defs.firewall_steps.reset_to_factory_default") as mock_reset:
            cpe_factory_default_state(dm, ctx)
            mock_reset.assert_called_once_with(cpe.firewall)

        assert ctx.cpe is cpe

    def test_looks_up_cpe_by_typed_protocol(self):
        from testprotocols.devices.cpe import CpeDevice

        cpe = MagicMock()
        dm = MagicMock()
        dm.get_device_by_type.return_value = cpe
        ctx = SimpleNamespace()

        with patch("step_defs.firewall_steps.reset_to_factory_default"):
            cpe_factory_default_state(dm, ctx)

        dm.get_device_by_type.assert_called_once_with(CpeDevice)

    def test_propagates_reset_failure(self):
        cpe = MagicMock()
        dm = MagicMock()
        dm.get_device_by_type.return_value = cpe
        ctx = SimpleNamespace()

        with patch(
            "step_defs.firewall_steps.reset_to_factory_default",
            side_effect=RuntimeError("uci commit failed"),
        ):
            with pytest.raises(RuntimeError, match="uci commit failed"):
                cpe_factory_default_state(dm, ctx)


# ============================================================================
# discover_devices_by_location
# ============================================================================


class TestDiscoverDevicesByLocation:
    def _dm(self, wan_devices: list[Any], lan_devices: list[Any]) -> Any:
        from testprotocols.devices.client import LanClientDevice
        from testprotocols.devices.wan import WanServerDevice

        dm = MagicMock()

        def by_type(proto: type) -> dict[str, Any]:
            if proto is WanServerDevice:
                return {d.device_name: d for d in wan_devices}
            if proto is LanClientDevice:
                return {d.device_name: d for d in lan_devices}
            return {}

        dm.get_devices_by_type.side_effect = by_type
        return dm

    def test_assigns_distinct_wan_devices_in_name_order(self):
        wan1 = _make_typed_device("wandevice1")
        wan2 = _make_typed_device("wandevice2")
        lan = _make_typed_device("lan")
        dm = self._dm([wan1, wan2], [lan])
        ctx = SimpleNamespace()
        datatable = [
            ["role", "network_location"],
            ["wan_server", "WAN"],
            ["wan_client", "WAN"],
            ["lan_host", "LAN"],
        ]

        discover_devices_by_location(dm, ctx, datatable)

        assert ctx.wan_server is wan1
        assert ctx.wan_client is wan2
        assert ctx.lan_host is lan
        assert hasattr(ctx, "scenario_start_time")

    def test_raises_when_no_device_satisfies_protocol(self):
        wan1 = _make_typed_device("wandevice1")
        dm = self._dm([wan1], [])  # no LAN devices
        ctx = SimpleNamespace()
        datatable = [
            ["role", "network_location"],
            ["lan_host", "LAN"],
        ]

        with pytest.raises(AssertionError, match="LanClientDevice"):
            discover_devices_by_location(dm, ctx, datatable)

    def test_raises_when_more_roles_than_devices_at_a_location(self):
        wan1 = _make_typed_device("wandevice1")
        dm = self._dm([wan1], [])
        ctx = SimpleNamespace()
        datatable = [
            ["role", "network_location"],
            ["wan_server", "WAN"],
            ["wan_client", "WAN"],
        ]

        with pytest.raises(AssertionError, match="WanServerDevice"):
            discover_devices_by_location(dm, ctx, datatable)

    def test_raises_on_unknown_location_label(self):
        dm = self._dm([], [])
        ctx = SimpleNamespace()
        datatable = [
            ["role", "network_location"],
            ["weird_role", "DMZ"],
        ]

        with pytest.raises(AssertionError, match="not mapped"):
            discover_devices_by_location(dm, ctx, datatable)


# ============================================================================
# role_probes_cpe_wan_port
# ============================================================================


class TestRoleProbesCpeWanPort:
    def _ctx(self, probe_result: bool) -> tuple[Any, Any, Any]:
        actor = MagicMock()
        actor.network_probe.tcp_can_connect.return_value = probe_result
        cpe = MagicMock()
        cpe.wan_endpoint.get_ipv4_addr.return_value = "10.1.1.22"
        ctx = SimpleNamespace(wan_client=actor, cpe=cpe)
        return ctx, actor, cpe

    def test_records_reachable_true_when_probe_succeeds(self):
        ctx, actor, cpe = self._ctx(True)

        role_probes_cpe_wan_port("wan_client", 80, ctx)

        cpe.wan_endpoint.get_ipv4_addr.assert_called_once_with()
        actor.network_probe.tcp_can_connect.assert_called_once_with("10.1.1.22", 80)
        assert ctx.last_probe_reachable is True
        assert ctx.last_probe_target == ("cpe_wan", "10.1.1.22", 80)

    def test_records_reachable_false_when_probe_blocked(self):
        ctx, _, _ = self._ctx(False)

        role_probes_cpe_wan_port("wan_client", 80, ctx)

        assert ctx.last_probe_reachable is False

    def test_default_variant_does_not_pass_timeout_kwarg(self):
        """Default step should call tcp_can_connect without a timeout, so the
        capability's own default applies."""
        ctx, actor, _ = self._ctx(True)

        role_probes_cpe_wan_port("wan_client", 80, ctx)

        _, kwargs = actor.network_probe.tcp_can_connect.call_args
        assert "timeout" not in kwargs

    def test_within_variant_passes_timeout_kwarg(self):
        ctx, actor, _ = self._ctx(True)

        role_probes_cpe_wan_port_within("wan_client", 80, 15, ctx)

        actor.network_probe.tcp_can_connect.assert_called_once_with(
            "10.1.1.22", 80, timeout=15
        )
        assert ctx.last_probe_reachable is True
        assert ctx.last_probe_target == ("cpe_wan", "10.1.1.22", 80)

    def test_within_variant_records_unreachable(self):
        ctx, _, _ = self._ctx(False)

        role_probes_cpe_wan_port_within("wan_client", 80, 1, ctx)

        assert ctx.last_probe_reachable is False


# ============================================================================
# cpe_denies_connection
# ============================================================================


class TestCpeDeniesConnection:
    def test_passes_when_probe_unreachable(self):
        ctx = SimpleNamespace(
            last_probe_reachable=False,
            last_probe_target=("cpe_wan", "10.1.1.22", 80),
        )

        cpe_denies_connection(ctx)  # no raise

    def test_fails_when_probe_was_reachable(self):
        ctx = SimpleNamespace(
            last_probe_reachable=True,
            last_probe_target=("cpe_wan", "10.1.1.22", 80),
        )

        with pytest.raises(AssertionError, match="Expected CPE to deny"):
            cpe_denies_connection(ctx)

    def test_fails_when_no_prior_probe(self):
        ctx = SimpleNamespace()

        with pytest.raises(AssertionError, match="No prior probe"):
            cpe_denies_connection(ctx)


# ============================================================================
# role_http_gets_target
# ============================================================================


class TestRoleHttpGetsTarget:
    def _ctx(self, reachable: bool, target_ipv4: str = "172.25.1.2") -> tuple[Any, Any]:
        actor = MagicMock()
        actor.http_client.curl.return_value = reachable
        target = MagicMock()
        target.data_plane_endpoint.get_ipv4_addr.return_value = target_ipv4
        target.device_name = "wandevice1"
        ctx = SimpleNamespace(lan_host=actor, wan_server=target)
        return actor, ctx

    def test_records_reachable_true(self):
        actor, ctx = self._ctx(reachable=True)

        role_http_gets_target("lan_host", "wan_server", ctx)

        actor.http_client.curl.assert_called_once_with("172.25.1.2", protocol="http")
        assert ctx.last_http_target == "wan_server"
        assert ctx.last_http_reachable is True

    def test_records_reachable_false(self):
        _, ctx = self._ctx(reachable=False)

        role_http_gets_target("lan_host", "wan_server", ctx)

        assert ctx.last_http_reachable is False

    def test_uses_target_get_data_plane_ipv4_addr(self):
        actor, ctx = self._ctx(reachable=True, target_ipv4="192.168.1.50")

        role_http_gets_target("lan_host", "wan_server", ctx)

        actor.http_client.curl.assert_called_once_with("192.168.1.50", protocol="http")


# ============================================================================
# target_is_reachable
# ============================================================================


class TestTargetIsReachable:
    def test_passes_when_last_get_reached_target(self):
        ctx = SimpleNamespace(last_http_target="wan_server", last_http_reachable=True)
        target_is_reachable("wan_server", ctx)  # no raise

    def test_fails_when_last_get_unreachable(self):
        ctx = SimpleNamespace(last_http_target="wan_server", last_http_reachable=False)

        with pytest.raises(AssertionError, match="reachable=False"):
            target_is_reachable("wan_server", ctx)

    def test_fails_when_target_role_differs(self):
        ctx = SimpleNamespace(last_http_target="lan_host", last_http_reachable=True)

        with pytest.raises(AssertionError, match="not 'wan_server'"):
            target_is_reachable("wan_server", ctx)

    def test_fails_when_no_prior_get(self):
        ctx = SimpleNamespace()

        with pytest.raises(AssertionError, match="No prior HTTP GET"):
            target_is_reachable("wan_server", ctx)
