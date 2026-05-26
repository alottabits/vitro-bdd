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
    admin_adds_egress_deny_rule,
    admin_removes_egress_deny_rule,
    cpe_denies_connection,
    cpe_factory_default_state,
    cpe_returns_to_service_within,
    discover_devices_by_location,
    get_cpe,
    get_device_by_role,
    get_endpoint_by_role,
    operator_adds_port_forward,
    operator_removes_port_forward,
    operator_reboots_the_cpe,
    role_http_gets_target,
    role_http_gets_target_via_cpe_wan,
    role_probes_cpe_wan_port,
    role_probes_cpe_wan_port_within,
    role_recovers_lan_connectivity_within,
    target_is_not_reachable,
    target_is_reachable,
)
from testprotocols.models.firewall import FirewallRule, PortMapping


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


# ============================================================================
# target_is_not_reachable
# ============================================================================


class TestTargetIsNotReachable:
    def test_passes_when_last_get_unreachable(self):
        ctx = SimpleNamespace(last_http_target="lan_server", last_http_reachable=False)
        target_is_not_reachable("lan_server", ctx)  # no raise

    def test_fails_when_last_get_reached(self):
        ctx = SimpleNamespace(last_http_target="lan_server", last_http_reachable=True)

        with pytest.raises(AssertionError, match="reachable=True"):
            target_is_not_reachable("lan_server", ctx)

    def test_fails_when_target_role_differs(self):
        ctx = SimpleNamespace(last_http_target="wan_server", last_http_reachable=False)

        with pytest.raises(AssertionError, match="not 'lan_server'"):
            target_is_not_reachable("lan_server", ctx)

    def test_fails_when_no_prior_get(self):
        ctx = SimpleNamespace()

        with pytest.raises(AssertionError, match="No prior HTTP GET"):
            target_is_not_reachable("lan_server", ctx)


# ============================================================================
# operator_adds_port_forward
# ============================================================================


def _ctx_with_cpe_and_target(target_ipv4: str = "192.168.1.10") -> tuple[Any, Any, Any]:
    cpe = MagicMock()
    target = MagicMock()
    target.data_plane_endpoint.get_ipv4_addr.return_value = target_ipv4
    ctx = SimpleNamespace(cpe=cpe, lan_server=target)
    return ctx, cpe, target


class TestOperatorAddsPortForward:
    def test_adds_mapping_with_resolved_internal_host(self):
        ctx, cpe, _ = _ctx_with_cpe_and_target("192.168.1.10")

        gen = operator_adds_port_forward("lan_http", 80, "lan_server", 80, ctx)
        next(gen)  # advance through add into yield

        mapping = cpe.firewall.add_port_mapping.call_args.args[0]
        assert isinstance(mapping, PortMapping)
        assert mapping.name == "lan_http"
        assert mapping.external_port == 80
        assert mapping.protocol == "tcp"
        assert mapping.internal_host == "192.168.1.10"
        assert mapping.internal_port == 80

    def test_teardown_removes_port_mapping_when_still_present(self):
        ctx, cpe, _ = _ctx_with_cpe_and_target()
        # Simulate: scenario didn't explicitly remove → mapping still listed
        cpe.firewall.list_port_mappings.return_value = [
            PortMapping(
                name="lan_http",
                external_port=80,
                protocol="tcp",
                internal_host="192.168.1.10",
                internal_port=80,
            )
        ]

        gen = operator_adds_port_forward("lan_http", 80, "lan_server", 80, ctx)
        next(gen)
        cpe.firewall.remove_port_mapping.reset_mock()

        with pytest.raises(StopIteration):
            next(gen)

        cpe.firewall.remove_port_mapping.assert_called_once_with("lan_http")

    def test_teardown_skips_remove_when_already_removed(self):
        """Idempotent: if the scenario removed it explicitly, the teardown
        sees an empty list and never calls remove_port_mapping."""
        ctx, cpe, _ = _ctx_with_cpe_and_target()
        cpe.firewall.list_port_mappings.return_value = []  # explicitly removed

        gen = operator_adds_port_forward("lan_http", 80, "lan_server", 80, ctx)
        next(gen)
        cpe.firewall.remove_port_mapping.reset_mock()

        with pytest.raises(StopIteration):
            next(gen)

        cpe.firewall.remove_port_mapping.assert_not_called()

    def test_teardown_propagates_real_remove_failures(self):
        """If the mapping IS still present (so remove should run) and the
        remove raises (e.g. SSH dropped, UCI commit failed), the exception
        bubbles up — we don't silently mask infrastructure errors."""
        ctx, cpe, _ = _ctx_with_cpe_and_target()
        cpe.firewall.list_port_mappings.return_value = [
            PortMapping(
                name="lan_http",
                external_port=80,
                protocol="tcp",
                internal_host="192.168.1.10",
                internal_port=80,
            )
        ]
        cpe.firewall.remove_port_mapping.side_effect = RuntimeError(
            "ssh connection lost"
        )

        gen = operator_adds_port_forward("lan_http", 80, "lan_server", 80, ctx)
        next(gen)

        with pytest.raises(RuntimeError, match="ssh connection lost"):
            next(gen)

    def test_teardown_propagates_list_failures(self):
        """If even the existence check fails (SSH dropped during teardown),
        the exception propagates — not silently swallowed."""
        ctx, cpe, _ = _ctx_with_cpe_and_target()
        cpe.firewall.list_port_mappings.side_effect = RuntimeError(
            "ssh connection lost"
        )

        gen = operator_adds_port_forward("lan_http", 80, "lan_server", 80, ctx)
        next(gen)

        with pytest.raises(RuntimeError, match="ssh connection lost"):
            next(gen)

    def test_propagates_add_failure(self):
        ctx, cpe, _ = _ctx_with_cpe_and_target()
        cpe.firewall.add_port_mapping.side_effect = RuntimeError("uci commit failed")

        gen = operator_adds_port_forward("lan_http", 80, "lan_server", 80, ctx)
        with pytest.raises(RuntimeError, match="uci commit failed"):
            next(gen)

    def test_supports_asymmetric_ports(self):
        ctx, cpe, _ = _ctx_with_cpe_and_target()

        gen = operator_adds_port_forward("lan_http_wrong", 8080, "lan_server", 80, ctx)
        next(gen)

        mapping = cpe.firewall.add_port_mapping.call_args.args[0]
        assert mapping.external_port == 8080
        assert mapping.internal_port == 80


# ============================================================================
# operator_removes_port_forward
# ============================================================================


class TestOperatorRemovesPortForward:
    def test_calls_remove_with_given_name(self):
        cpe = MagicMock()
        ctx = SimpleNamespace(cpe=cpe)

        operator_removes_port_forward("lan_http", ctx)

        cpe.firewall.remove_port_mapping.assert_called_once_with("lan_http")

    def test_propagates_remove_failure(self):
        cpe = MagicMock()
        cpe.firewall.remove_port_mapping.side_effect = RuntimeError("no such mapping")
        ctx = SimpleNamespace(cpe=cpe)

        with pytest.raises(RuntimeError, match="no such mapping"):
            operator_removes_port_forward("missing", ctx)


# ============================================================================
# role_http_gets_target_via_cpe_wan
# ============================================================================


class TestRoleHttpGetsTargetViaCpeWan:
    def _ctx(self, reachable: bool) -> tuple[Any, Any, Any]:
        actor = MagicMock()
        actor.http_client.curl.return_value = reachable
        target = MagicMock()
        target.device_name = "lan"
        cpe = MagicMock()
        cpe.wan_endpoint.get_ipv4_addr.return_value = "10.1.1.22"
        ctx = SimpleNamespace(wan_client=actor, lan_server=target, cpe=cpe)
        return actor, cpe, ctx

    def test_curls_cpe_wan_ip_with_port(self):
        actor, cpe, ctx = self._ctx(reachable=True)

        role_http_gets_target_via_cpe_wan("wan_client", "lan_server", 80, ctx)

        cpe.wan_endpoint.get_ipv4_addr.assert_called_once_with()
        actor.http_client.curl.assert_called_once_with(
            "10.1.1.22", protocol="http", port=80
        )
        assert ctx.last_http_target == "lan_server"
        assert ctx.last_http_reachable is True

    def test_records_unreachable(self):
        actor, _, ctx = self._ctx(reachable=False)

        role_http_gets_target_via_cpe_wan("wan_client", "lan_server", 80, ctx)

        assert ctx.last_http_reachable is False

    def test_raises_when_target_role_unbound(self):
        actor = MagicMock()
        cpe = MagicMock()
        cpe.wan_endpoint.get_ipv4_addr.return_value = "10.1.1.22"
        ctx = SimpleNamespace(wan_client=actor, cpe=cpe)  # no lan_server!

        with pytest.raises(ValueError, match="lan_server"):
            role_http_gets_target_via_cpe_wan("wan_client", "lan_server", 80, ctx)


# ============================================================================
# admin_adds_egress_deny_rule
# ============================================================================


def _ctx_with_egress_deny_actors(
    src_ipv4: str = "192.168.10.234",
    dst_ipv4: str = "172.25.1.2",
) -> tuple[Any, Any]:
    cpe = MagicMock()
    actor = MagicMock()
    actor.data_plane_endpoint.get_ipv4_addr.return_value = src_ipv4
    target = MagicMock()
    target.data_plane_endpoint.get_ipv4_addr.return_value = dst_ipv4
    ctx = SimpleNamespace(cpe=cpe, lan_client=actor, wan_blocked=target)
    return cpe, ctx


class TestAdminAddsEgressDenyRule:
    def test_adds_rule_with_resolved_src_and_dst_cidrs(self):
        cpe, ctx = _ctx_with_egress_deny_actors("192.168.10.234", "172.25.1.2")

        gen = admin_adds_egress_deny_rule("lan_client", "wan_blocked", ctx)
        next(gen)

        chain, rule = cpe.firewall.add_rule.call_args.args
        assert chain == "FORWARD"
        assert isinstance(rule, FirewallRule)
        assert rule.name == "deny_lan_client_to_wan_blocked"
        assert rule.action == "deny"
        assert rule.src_cidr == "192.168.10.234/32"
        assert rule.dst_cidr == "172.25.1.2/32"
        assert rule.protocol == "any"

    def test_teardown_removes_rule_when_still_present(self):
        cpe, ctx = _ctx_with_egress_deny_actors()
        cpe.firewall.list_rules.return_value = [
            FirewallRule(
                name="deny_lan_client_to_wan_blocked",
                action="deny",
                protocol="any",
                src_cidr="192.168.10.234/32",
                dst_cidr="172.25.1.2/32",
                dst_port="any",
            )
        ]

        gen = admin_adds_egress_deny_rule("lan_client", "wan_blocked", ctx)
        next(gen)
        cpe.firewall.remove_rule.reset_mock()

        with pytest.raises(StopIteration):
            next(gen)

        cpe.firewall.remove_rule.assert_called_once_with(
            "FORWARD", "deny_lan_client_to_wan_blocked"
        )

    def test_teardown_skips_remove_when_already_removed(self):
        cpe, ctx = _ctx_with_egress_deny_actors()
        cpe.firewall.list_rules.return_value = []  # already removed

        gen = admin_adds_egress_deny_rule("lan_client", "wan_blocked", ctx)
        next(gen)
        cpe.firewall.remove_rule.reset_mock()

        with pytest.raises(StopIteration):
            next(gen)

        cpe.firewall.remove_rule.assert_not_called()

    def test_teardown_propagates_real_remove_failures(self):
        cpe, ctx = _ctx_with_egress_deny_actors()
        cpe.firewall.list_rules.return_value = [
            FirewallRule(
                name="deny_lan_client_to_wan_blocked",
                action="deny",
                protocol="any",
                src_cidr="192.168.10.234/32",
                dst_cidr="172.25.1.2/32",
                dst_port="any",
            )
        ]
        cpe.firewall.remove_rule.side_effect = RuntimeError("ssh connection lost")

        gen = admin_adds_egress_deny_rule("lan_client", "wan_blocked", ctx)
        next(gen)

        with pytest.raises(RuntimeError, match="ssh connection lost"):
            next(gen)

    def test_teardown_propagates_list_failures(self):
        cpe, ctx = _ctx_with_egress_deny_actors()
        cpe.firewall.list_rules.side_effect = RuntimeError("ssh connection lost")

        gen = admin_adds_egress_deny_rule("lan_client", "wan_blocked", ctx)
        next(gen)

        with pytest.raises(RuntimeError, match="ssh connection lost"):
            next(gen)

    def test_propagates_add_rule_failure(self):
        cpe, ctx = _ctx_with_egress_deny_actors()
        cpe.firewall.add_rule.side_effect = RuntimeError("uci commit failed")

        gen = admin_adds_egress_deny_rule("lan_client", "wan_blocked", ctx)
        with pytest.raises(RuntimeError, match="uci commit failed"):
            next(gen)


# ============================================================================
# admin_removes_egress_deny_rule
# ============================================================================


class TestAdminRemovesEgressDenyRule:
    def test_removes_rule_by_deterministic_name(self):
        cpe = MagicMock()
        ctx = SimpleNamespace(cpe=cpe)

        admin_removes_egress_deny_rule("lan_client", "wan_blocked", ctx)

        cpe.firewall.remove_rule.assert_called_once_with(
            "FORWARD", "deny_lan_client_to_wan_blocked"
        )

    def test_propagates_remove_failure(self):
        cpe = MagicMock()
        cpe.firewall.remove_rule.side_effect = RuntimeError("no such rule")
        ctx = SimpleNamespace(cpe=cpe)

        with pytest.raises(RuntimeError, match="no such rule"):
            admin_removes_egress_deny_rule("lan_client", "wan_blocked", ctx)


# ============================================================================
# operator_reboots_the_cpe / cpe_returns_to_service_within
# ============================================================================


class TestOperatorRebootsTheCpe:
    def test_calls_device_lifecycle_reset(self):
        cpe = MagicMock()
        ctx = SimpleNamespace(cpe=cpe)

        operator_reboots_the_cpe(ctx)

        cpe.device_lifecycle.reset.assert_called_once_with()

    def test_propagates_reset_failure(self):
        cpe = MagicMock()
        cpe.device_lifecycle.reset.side_effect = RuntimeError("console lost")
        ctx = SimpleNamespace(cpe=cpe)

        with pytest.raises(RuntimeError, match="console lost"):
            operator_reboots_the_cpe(ctx)

    def test_raises_when_cpe_unbound(self):
        ctx = SimpleNamespace()
        with pytest.raises(ValueError, match="cpe"):
            operator_reboots_the_cpe(ctx)


class TestCpeReturnsToServiceWithin:
    def test_calls_wait_for_boot_with_timeout(self):
        cpe = MagicMock()
        ctx = SimpleNamespace(cpe=cpe)

        cpe_returns_to_service_within(120, ctx)

        cpe.device_lifecycle.wait_for_boot.assert_called_once_with(timeout_s=120)

    def test_propagates_timeout_error_from_wait(self):
        cpe = MagicMock()
        cpe.device_lifecycle.wait_for_boot.side_effect = TimeoutError(
            "no post-reboot Boot Inform"
        )
        ctx = SimpleNamespace(cpe=cpe)

        with pytest.raises(TimeoutError, match="post-reboot Boot Inform"):
            cpe_returns_to_service_within(120, ctx)

    def test_passes_through_arbitrary_timeout(self):
        cpe = MagicMock()
        ctx = SimpleNamespace(cpe=cpe)

        cpe_returns_to_service_within(30, ctx)

        cpe.device_lifecycle.wait_for_boot.assert_called_once_with(timeout_s=30)


# ============================================================================
# role_recovers_lan_connectivity_within
# ============================================================================


class TestRoleRecoversLanConnectivityWithin:
    def _ctx(self, side_effect: Any) -> tuple[Any, Any]:
        device = MagicMock()
        device.data_plane_endpoint.get_ipv4_addr.side_effect = side_effect
        ctx = SimpleNamespace(lan_server=device)
        return device, ctx

    def test_returns_when_endpoint_reports_ip(self):
        device, ctx = self._ctx(side_effect=["", "", "192.168.10.234"])

        with patch("step_defs.firewall_steps.wait_for_endpoint_ready") as mock_wait:
            role_recovers_lan_connectivity_within("lan_server", 30, ctx)
            mock_wait.assert_called_once_with(device.data_plane_endpoint, timeout_s=30)

    def test_propagates_timeout_when_endpoint_never_ready(self):
        device, ctx = self._ctx(side_effect=[""] * 100)

        with patch(
            "step_defs.firewall_steps.wait_for_endpoint_ready",
            side_effect=TimeoutError("endpoint did not become ready within 30s"),
        ):
            with pytest.raises(TimeoutError, match="did not become ready"):
                role_recovers_lan_connectivity_within("lan_server", 30, ctx)

    def test_raises_when_role_unbound(self):
        ctx = SimpleNamespace()

        with pytest.raises(ValueError, match="lan_server"):
            role_recovers_lan_connectivity_within("lan_server", 30, ctx)
