"""Unit tests for firewall_steps step definitions.

Devices and the vt_context are mocked with plain ``MagicMock`` / ``SimpleNamespace``
per the project's mocking convention (architecture-overview.md §8 — protocol
contract validation comes from static type checking, not from spec'd mocks).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from step_defs.firewall_steps import (
    cpe_denies_connection,
    cpe_factory_default_state,
    cpe_wan_ip,
    discover_devices_by_location,
    get_device_by_role,
    role_http_gets_target,
    role_probes_cpe_wan_port,
    target_is_reachable,
)


# ============================================================================
# Helpers / fixtures
# ============================================================================


def _make_device(name: str, network_location: str, **extra: Any) -> Any:
    """Build a MagicMock device with a config dict and device_name property."""
    config = {"name": name, "network_location": network_location, **extra}
    device = MagicMock()
    device.config = config
    device.device_name = name
    return device


def _run_yield_setup(gen: Any) -> None:
    """Advance a generator step through its yield (setup phase only)."""
    next(gen)


def _run_yield_teardown(gen: Any) -> None:
    """Drive the generator past yield into its teardown block."""
    with pytest.raises(StopIteration):
        next(gen)


# ============================================================================
# get_device_by_role
# ============================================================================


class TestGetDeviceByRole:
    def test_returns_bound_device(self):
        device = _make_device("wandevice1", "WAN")
        ctx = SimpleNamespace(wan_server=device)

        result = get_device_by_role(ctx, "wan_server")

        assert result is device

    def test_raises_when_role_unbound(self):
        ctx = SimpleNamespace()

        with pytest.raises(ValueError, match="wan_server"):
            get_device_by_role(ctx, "wan_server")


# ============================================================================
# cpe_wan_ip
# ============================================================================


class TestCpeWanIp:
    def test_queries_ip_interface_with_inventory_wan_iface(self):
        cpe = MagicMock()
        cpe.config = {"wan_iface": "eth1"}
        cpe.ip_interface.get_interface_ipv4addr.return_value = "172.25.1.1"

        result = cpe_wan_ip(cpe)

        cpe.ip_interface.get_interface_ipv4addr.assert_called_once_with("eth1")
        assert result == "172.25.1.1"

    def test_propagates_capability_errors(self):
        cpe = MagicMock()
        cpe.config = {"wan_iface": "eth1"}
        cpe.ip_interface.get_interface_ipv4addr.side_effect = RuntimeError("no link")

        with pytest.raises(RuntimeError, match="no link"):
            cpe_wan_ip(cpe)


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
    def _dm_with(self, *devices: Any) -> Any:
        dm = MagicMock()
        dm.get_devices_by_type.return_value = {d.device_name: d for d in devices}
        return dm

    def test_assigns_distinct_wan_devices_in_name_order(self):
        wan1 = _make_device("wandevice1", "WAN")
        wan2 = _make_device("wandevice2", "WAN")
        lan = _make_device("lan", "LAN")
        dm = self._dm_with(wan1, wan2, lan)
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

    def test_raises_when_no_device_matches_location(self):
        wan1 = _make_device("wandevice1", "WAN")
        dm = self._dm_with(wan1)
        ctx = SimpleNamespace()
        datatable = [
            ["role", "network_location"],
            ["lan_host", "LAN"],
        ]

        with pytest.raises(AssertionError, match="network_location='LAN'"):
            discover_devices_by_location(dm, ctx, datatable)

    def test_raises_when_more_roles_than_devices_at_a_location(self):
        wan1 = _make_device("wandevice1", "WAN")
        dm = self._dm_with(wan1)
        ctx = SimpleNamespace()
        datatable = [
            ["role", "network_location"],
            ["wan_server", "WAN"],
            ["wan_client", "WAN"],
        ]

        with pytest.raises(AssertionError, match="network_location='WAN'"):
            discover_devices_by_location(dm, ctx, datatable)


# ============================================================================
# role_probes_cpe_wan_port
# ============================================================================


class TestRoleProbesCpeWanPort:
    def _ctx_with_actor_and_cpe(self, probe_output: str) -> tuple[Any, Any, Any]:
        actor = MagicMock()
        actor.execute_command.return_value = probe_output
        cpe = MagicMock()
        cpe.config = {"wan_iface": "eth1"}
        cpe.ip_interface.get_interface_ipv4addr.return_value = "172.25.1.1"
        ctx = SimpleNamespace(wan_client=actor, cpe=cpe)
        return ctx, actor, cpe

    def test_records_rc_zero_when_probe_succeeds(self):
        ctx, actor, _ = self._ctx_with_actor_and_cpe(
            "Connection to 172.25.1.1 80 succeeded!\nPROBE_RC=0\n"
        )

        role_probes_cpe_wan_port("wan_client", 80, ctx)

        cmd = actor.execute_command.call_args.args[0]
        assert "172.25.1.1" in cmd
        assert "80" in cmd
        assert ctx.last_probe_rc == 0
        assert ctx.last_probe_target == ("cpe_wan", "172.25.1.1", 80)

    def test_records_non_zero_rc_when_probe_blocked(self):
        ctx, _, _ = self._ctx_with_actor_and_cpe("PROBE_RC=1\n")

        role_probes_cpe_wan_port("wan_client", 80, ctx)

        assert ctx.last_probe_rc == 1

    def test_raises_when_probe_marker_missing(self):
        ctx, _, _ = self._ctx_with_actor_and_cpe("nothing useful here\n")

        with pytest.raises(AssertionError, match="PROBE_RC marker missing"):
            role_probes_cpe_wan_port("wan_client", 80, ctx)


# ============================================================================
# cpe_denies_connection
# ============================================================================


class TestCpeDeniesConnection:
    def test_passes_when_probe_rc_non_zero(self):
        ctx = SimpleNamespace(
            last_probe_rc=1, last_probe_target=("cpe_wan", "172.25.1.1", 80)
        )

        cpe_denies_connection(ctx)  # no exception → pass

    def test_fails_when_probe_rc_zero(self):
        ctx = SimpleNamespace(
            last_probe_rc=0, last_probe_target=("cpe_wan", "172.25.1.1", 80)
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
    def _ctx(self, output: str, target_ipv4: str = "172.25.1.2") -> tuple[Any, Any]:
        actor = MagicMock()
        actor.execute_command.return_value = output
        target = MagicMock()
        target.config = {"name": "wandevice1", "ipv4_addr": target_ipv4}
        target.device_name = "wandevice1"
        ctx = SimpleNamespace(lan_host=actor, wan_server=target)
        return actor, ctx

    def test_records_status_200(self):
        actor, ctx = self._ctx("HTTP_CODE=200\n")

        role_http_gets_target("lan_host", "wan_server", ctx)

        cmd = actor.execute_command.call_args.args[0]
        assert "http://172.25.1.2/" in cmd
        assert ctx.last_http_target == "wan_server"
        assert ctx.last_http_status == 200

    def test_records_zero_when_unreachable(self):
        _, ctx = self._ctx("HTTP_CODE=000\n")

        role_http_gets_target("lan_host", "wan_server", ctx)

        assert ctx.last_http_status == 0

    def test_falls_back_to_ipaddr_when_no_ipv4_addr(self):
        actor = MagicMock()
        actor.execute_command.return_value = "HTTP_CODE=403\n"
        target = MagicMock()
        target.config = {"name": "lan", "ipaddr": "192.168.55.8"}
        target.device_name = "lan"
        ctx = SimpleNamespace(actor=actor, peer=target)

        role_http_gets_target("actor", "peer", ctx)

        cmd = actor.execute_command.call_args.args[0]
        assert "http://192.168.55.8/" in cmd

    def test_raises_when_target_has_no_ip(self):
        actor = MagicMock()
        target = MagicMock()
        target.config = {"name": "noip"}
        target.device_name = "noip"
        ctx = SimpleNamespace(actor=actor, peer=target)

        with pytest.raises(AssertionError, match="no ipv4_addr"):
            role_http_gets_target("actor", "peer", ctx)

    def test_raises_when_http_code_marker_missing(self):
        _, ctx = self._ctx("nothing useful here\n")

        with pytest.raises(AssertionError, match="HTTP_CODE marker missing"):
            role_http_gets_target("lan_host", "wan_server", ctx)


# ============================================================================
# target_is_reachable
# ============================================================================


class TestTargetIsReachable:
    def test_passes_on_any_non_zero_status_200(self):
        ctx = SimpleNamespace(last_http_target="wan_server", last_http_status=200)
        target_is_reachable("wan_server", ctx)  # no raise

    def test_passes_on_403_forbidden(self):
        # lighttpd default with no index file returns 403 — still proves reachability
        ctx = SimpleNamespace(last_http_target="wan_server", last_http_status=403)
        target_is_reachable("wan_server", ctx)  # no raise

    def test_passes_on_404(self):
        ctx = SimpleNamespace(last_http_target="wan_server", last_http_status=404)
        target_is_reachable("wan_server", ctx)  # no raise

    def test_fails_when_status_zero_no_response(self):
        ctx = SimpleNamespace(last_http_target="wan_server", last_http_status=0)

        with pytest.raises(AssertionError, match="curl could not connect"):
            target_is_reachable("wan_server", ctx)

    def test_fails_when_target_role_differs(self):
        ctx = SimpleNamespace(last_http_target="lan_host", last_http_status=200)

        with pytest.raises(AssertionError, match="not 'wan_server'"):
            target_is_reachable("wan_server", ctx)

    def test_fails_when_no_prior_get(self):
        ctx = SimpleNamespace()

        with pytest.raises(AssertionError, match="No prior HTTP GET"):
            target_is_reachable("wan_server", ctx)


# Suppress an unused-import warning that mypy might raise for `cast` in tests
_ = cast
