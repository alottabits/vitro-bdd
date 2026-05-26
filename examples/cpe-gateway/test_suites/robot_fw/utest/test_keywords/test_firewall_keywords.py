"""Unit tests for Robot keyword library (cpe-gateway).

Mirror of ``pytest_fw/unit/test_step_defs/test_firewall_steps.py``: the
same behavioural contract verified via the same MagicMock /
SimpleNamespace technique, just invoked through a single
``FirewallKeywords`` instance instead of free-function step defs.

The keyword library is imported via ``firewall_keywords_loader`` so
unit tests don't go through Robot's runner — pure pytest.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from .firewall_keywords_loader import FirewallKeywords
from .firewall_keywords_loader import firewall_keywords_module as fk
from testprotocols.models.firewall import FirewallRule, PortMapping


# ============================================================================
# Helpers
# ============================================================================


def _make_typed_device(name: str) -> Any:
    device = MagicMock()
    device.device_name = name
    return device


def _kw_with_ctx(**roles: Any) -> FirewallKeywords:
    """Build a FirewallKeywords instance with pre-bound roles on ``_context``."""
    kw = FirewallKeywords()
    kw._context.update(roles)
    return kw


# ============================================================================
# _require_role (the underlying lookup all role-based keywords use)
# ============================================================================


class TestRequireRole:
    def test_returns_bound_role(self):
        device = _make_typed_device("wandevice1")
        kw = _kw_with_ctx(wan_server=device)

        assert kw._require_role("wan_server") is device

    def test_raises_when_role_unbound(self):
        kw = FirewallKeywords()
        with pytest.raises(AssertionError, match="wan_server"):
            kw._require_role("wan_server")


class TestGetCpeAndEndpoint:
    def test_cpe_helper_returns_bound_cpe(self):
        cpe = _make_typed_device("cpe")
        kw = _kw_with_ctx(cpe=cpe)

        assert kw._cpe() is cpe

    def test_endpoint_helper_returns_bound_role(self):
        device = _make_typed_device("wandevice1")
        kw = _kw_with_ctx(wan_server=device)

        assert kw._endpoint("wan_server") is device


# ============================================================================
# CPE Is In Its Factory-Default Firewall State
# ============================================================================


class TestCpeFactoryDefaultState:
    def _patch_device_manager(self, monkeypatch, cpe: Any) -> Any:
        """Patch the module-level ``get_device_manager`` so the keyword
        body sees a fake DeviceManager that returns *cpe* when queried."""
        dm = MagicMock()
        dm.get_device_by_type.return_value = cpe
        monkeypatch.setattr(fk, "get_device_manager", lambda: dm)
        return dm

    def test_resets_firewall_and_binds_cpe_on_context(self, monkeypatch):
        cpe = MagicMock()
        self._patch_device_manager(monkeypatch, cpe)
        kw = FirewallKeywords()

        with patch.object(fk, "reset_to_factory_default") as mock_reset:
            kw.cpe_factory_default_state()
            mock_reset.assert_called_once_with(cpe.firewall)

        assert kw._context["cpe"] is cpe

    def test_looks_up_cpe_by_typed_protocol(self, monkeypatch):
        from testprotocols.devices.cpe import CpeDevice

        cpe = MagicMock()
        dm = self._patch_device_manager(monkeypatch, cpe)
        kw = FirewallKeywords()

        with patch.object(fk, "reset_to_factory_default"):
            kw.cpe_factory_default_state()

        dm.get_device_by_type.assert_called_once_with(CpeDevice)

    def test_propagates_reset_failure(self, monkeypatch):
        cpe = MagicMock()
        self._patch_device_manager(monkeypatch, cpe)
        kw = FirewallKeywords()

        with patch.object(
            fk,
            "reset_to_factory_default",
            side_effect=RuntimeError("uci commit failed"),
        ):
            with pytest.raises(RuntimeError, match="uci commit failed"):
                kw.cpe_factory_default_state()


# ============================================================================
# Discover Devices For Use Case
# ============================================================================


class TestDiscoverDevicesForUseCase:
    def _patch_dm(self, monkeypatch, wan: list[Any], lan: list[Any]) -> Any:
        from testprotocols.devices.client import LanClientDevice
        from testprotocols.devices.wan import WanServerDevice

        dm = MagicMock()

        def by_type(proto: type) -> dict[str, Any]:
            if proto is WanServerDevice:
                return {d.device_name: d for d in wan}
            if proto is LanClientDevice:
                return {d.device_name: d for d in lan}
            return {}

        dm.get_devices_by_type.side_effect = by_type
        monkeypatch.setattr(fk, "get_device_manager", lambda: dm)
        return dm

    def test_assigns_distinct_wan_devices_in_name_order(self, monkeypatch):
        wan1 = _make_typed_device("wandevice1")
        wan2 = _make_typed_device("wandevice2")
        lan = _make_typed_device("lan")
        self._patch_dm(monkeypatch, [wan1, wan2], [lan])

        kw = FirewallKeywords()
        kw.discover_devices_for_use_case(
            wan_server="WAN", wan_client="WAN", lan_host="LAN"
        )

        assert kw._context["wan_server"] is wan1
        assert kw._context["wan_client"] is wan2
        assert kw._context["lan_host"] is lan
        assert "scenario_start_time" in kw._context

    def test_raises_when_no_device_satisfies_protocol(self, monkeypatch):
        wan1 = _make_typed_device("wandevice1")
        self._patch_dm(monkeypatch, [wan1], [])

        kw = FirewallKeywords()
        with pytest.raises(AssertionError, match="LanClientDevice"):
            kw.discover_devices_for_use_case(lan_host="LAN")

    def test_raises_when_more_roles_than_devices_at_a_location(self, monkeypatch):
        wan1 = _make_typed_device("wandevice1")
        self._patch_dm(monkeypatch, [wan1], [])

        kw = FirewallKeywords()
        with pytest.raises(AssertionError, match="WanServerDevice"):
            kw.discover_devices_for_use_case(wan_server="WAN", wan_client="WAN")

    def test_raises_on_unknown_location_label(self, monkeypatch):
        self._patch_dm(monkeypatch, [], [])

        kw = FirewallKeywords()
        with pytest.raises(AssertionError, match="not mapped"):
            kw.discover_devices_for_use_case(weird_role="DMZ")


# ============================================================================
# Probes The CPE's WAN IP On Port
# ============================================================================


class TestProbesCpeWanPort:
    def _ctx(self, probe_result: bool) -> FirewallKeywords:
        actor = MagicMock()
        actor.network_probe.tcp_can_connect.return_value = probe_result
        cpe = MagicMock()
        cpe.wan_endpoint.get_ipv4_addr.return_value = "10.1.1.22"
        return _kw_with_ctx(wan_client=actor, cpe=cpe)

    def test_records_reachable_true_when_probe_succeeds(self):
        kw = self._ctx(True)

        kw.probes_cpe_wan_port("wan_client", 80)

        actor = kw._context["wan_client"]
        cpe = kw._context["cpe"]
        cpe.wan_endpoint.get_ipv4_addr.assert_called_once_with()
        actor.network_probe.tcp_can_connect.assert_called_once_with("10.1.1.22", 80)
        assert kw._context["last_probe_reachable"] is True
        assert kw._context["last_probe_target"] == ("cpe_wan", "10.1.1.22", 80)

    def test_records_reachable_false_when_probe_blocked(self):
        kw = self._ctx(False)

        kw.probes_cpe_wan_port("wan_client", 80)

        assert kw._context["last_probe_reachable"] is False

    def test_default_variant_does_not_pass_timeout_kwarg(self):
        kw = self._ctx(True)

        kw.probes_cpe_wan_port("wan_client", 80)

        actor = kw._context["wan_client"]
        _, kwargs = actor.network_probe.tcp_can_connect.call_args
        assert "timeout" not in kwargs

    def test_within_variant_passes_timeout_kwarg(self):
        kw = self._ctx(True)

        kw.probes_cpe_wan_port_within_seconds("wan_client", 80, 15)

        actor = kw._context["wan_client"]
        actor.network_probe.tcp_can_connect.assert_called_once_with(
            "10.1.1.22", 80, timeout=15
        )

    def test_within_variant_records_unreachable(self):
        kw = self._ctx(False)

        kw.probes_cpe_wan_port_within_seconds("wan_client", 80, 1)

        assert kw._context["last_probe_reachable"] is False


# ============================================================================
# CPE Denies The Connection
# ============================================================================


class TestCpeDeniesConnection:
    def test_passes_when_probe_unreachable(self):
        kw = _kw_with_ctx(
            last_probe_reachable=False,
            last_probe_target=("cpe_wan", "10.1.1.22", 80),
        )
        kw.cpe_denies_connection()  # no raise

    def test_fails_when_probe_was_reachable(self):
        kw = _kw_with_ctx(
            last_probe_reachable=True,
            last_probe_target=("cpe_wan", "10.1.1.22", 80),
        )
        with pytest.raises(AssertionError, match="Expected CPE to deny"):
            kw.cpe_denies_connection()

    def test_fails_when_no_prior_probe(self):
        kw = FirewallKeywords()
        with pytest.raises(AssertionError, match="No prior probe"):
            kw.cpe_denies_connection()


# ============================================================================
# Issues An HTTP GET To
# ============================================================================


class TestIssuesHttpGetTo:
    def _ctx(
        self, reachable: bool, target_ipv4: str = "172.25.1.2"
    ) -> FirewallKeywords:
        actor = MagicMock()
        actor.http_client.curl.return_value = reachable
        target = MagicMock()
        target.data_plane_endpoint.get_ipv4_addr.return_value = target_ipv4
        target.device_name = "wandevice1"
        return _kw_with_ctx(lan_host=actor, wan_server=target)

    def test_records_reachable_true(self):
        kw = self._ctx(reachable=True)

        kw.issues_http_get_to("lan_host", "wan_server")

        actor = kw._context["lan_host"]
        actor.http_client.curl.assert_called_once_with("172.25.1.2", protocol="http")
        assert kw._context["last_http_target"] == "wan_server"
        assert kw._context["last_http_reachable"] is True

    def test_records_reachable_false(self):
        kw = self._ctx(reachable=False)

        kw.issues_http_get_to("lan_host", "wan_server")

        assert kw._context["last_http_reachable"] is False

    def test_uses_target_get_data_plane_ipv4_addr(self):
        kw = self._ctx(reachable=True, target_ipv4="192.168.1.50")

        kw.issues_http_get_to("lan_host", "wan_server")

        actor = kw._context["lan_host"]
        actor.http_client.curl.assert_called_once_with("192.168.1.50", protocol="http")


# ============================================================================
# Is Reachable / Is Not Reachable
# ============================================================================


class TestIsReachable:
    def test_passes_when_last_get_reached_target(self):
        kw = _kw_with_ctx(last_http_target="wan_server", last_http_reachable=True)
        kw.is_reachable("wan_server")  # no raise

    def test_fails_when_last_get_unreachable(self):
        kw = _kw_with_ctx(last_http_target="wan_server", last_http_reachable=False)
        with pytest.raises(AssertionError, match="reachable=False"):
            kw.is_reachable("wan_server")

    def test_fails_when_target_role_differs(self):
        kw = _kw_with_ctx(last_http_target="lan_host", last_http_reachable=True)
        with pytest.raises(AssertionError, match="not 'wan_server'"):
            kw.is_reachable("wan_server")

    def test_fails_when_no_prior_get(self):
        kw = FirewallKeywords()
        with pytest.raises(AssertionError, match="No prior HTTP GET"):
            kw.is_reachable("wan_server")


class TestIsNotReachable:
    def test_passes_when_last_get_unreachable(self):
        kw = _kw_with_ctx(last_http_target="lan_server", last_http_reachable=False)
        kw.is_not_reachable("lan_server")  # no raise

    def test_fails_when_last_get_reached(self):
        kw = _kw_with_ctx(last_http_target="lan_server", last_http_reachable=True)
        with pytest.raises(AssertionError, match="reachable=True"):
            kw.is_not_reachable("lan_server")

    def test_fails_when_target_role_differs(self):
        kw = _kw_with_ctx(last_http_target="wan_server", last_http_reachable=False)
        with pytest.raises(AssertionError, match="not 'lan_server'"):
            kw.is_not_reachable("lan_server")

    def test_fails_when_no_prior_get(self):
        kw = FirewallKeywords()
        with pytest.raises(AssertionError, match="No prior HTTP GET"):
            kw.is_not_reachable("lan_server")


# ============================================================================
# Operator Adds Port Forward (state-creating; register_teardown)
# ============================================================================


def _ctx_with_cpe_and_target(target_ipv4: str = "192.168.1.10") -> FirewallKeywords:
    cpe = MagicMock()
    target = MagicMock()
    target.data_plane_endpoint.get_ipv4_addr.return_value = target_ipv4
    return _kw_with_ctx(cpe=cpe, lan_server=target)


class TestOperatorAddsPortForward:
    def _patch_register_teardown(self, monkeypatch) -> Any:
        mock_rt = MagicMock(name="register_teardown")
        monkeypatch.setattr(fk, "register_teardown", mock_rt)
        return mock_rt

    def test_adds_mapping_with_resolved_internal_host(self, monkeypatch):
        kw = _ctx_with_cpe_and_target("192.168.1.10")
        self._patch_register_teardown(monkeypatch)

        kw.operator_adds_port_forward("lan_http", 80, "lan_server", 80)

        cpe = kw._context["cpe"]
        mapping = cpe.firewall.add_port_mapping.call_args.args[0]
        assert isinstance(mapping, PortMapping)
        assert mapping.name == "lan_http"
        assert mapping.external_port == 80
        assert mapping.protocol == "tcp"
        assert mapping.internal_host == "192.168.1.10"
        assert mapping.internal_port == 80

    def test_registers_teardown_with_cleanup_function(self, monkeypatch):
        kw = _ctx_with_cpe_and_target()
        mock_rt = self._patch_register_teardown(monkeypatch)

        kw.operator_adds_port_forward("lan_http", 80, "lan_server", 80)

        mock_rt.assert_called_once()
        args, _ = mock_rt.call_args
        description, fn, cpe_arg, name_arg = args
        assert "lan_http" in description
        assert fn is FirewallKeywords._cleanup_port_forward
        assert cpe_arg is kw._context["cpe"]
        assert name_arg == "lan_http"

    def test_propagates_add_failure(self, monkeypatch):
        kw = _ctx_with_cpe_and_target()
        kw._context["cpe"].firewall.add_port_mapping.side_effect = RuntimeError(
            "uci commit failed"
        )
        self._patch_register_teardown(monkeypatch)

        with pytest.raises(RuntimeError, match="uci commit failed"):
            kw.operator_adds_port_forward("lan_http", 80, "lan_server", 80)

    def test_supports_asymmetric_ports(self, monkeypatch):
        kw = _ctx_with_cpe_and_target()
        self._patch_register_teardown(monkeypatch)

        kw.operator_adds_port_forward("lan_http_wrong", 8080, "lan_server", 80)

        cpe = kw._context["cpe"]
        mapping = cpe.firewall.add_port_mapping.call_args.args[0]
        assert mapping.external_port == 8080
        assert mapping.internal_port == 80


class TestCleanupPortForward:
    """Direct tests of the static cleanup function the listener invokes."""

    def test_removes_when_still_present(self):
        cpe = MagicMock()
        cpe.firewall.list_port_mappings.return_value = [
            PortMapping(
                name="lan_http",
                external_port=80,
                protocol="tcp",
                internal_host="192.168.1.10",
                internal_port=80,
            )
        ]

        FirewallKeywords._cleanup_port_forward(cpe, "lan_http")

        cpe.firewall.remove_port_mapping.assert_called_once_with("lan_http")

    def test_skips_remove_when_already_removed(self):
        cpe = MagicMock()
        cpe.firewall.list_port_mappings.return_value = []

        FirewallKeywords._cleanup_port_forward(cpe, "lan_http")

        cpe.firewall.remove_port_mapping.assert_not_called()

    def test_propagates_real_remove_failures(self):
        cpe = MagicMock()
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

        with pytest.raises(RuntimeError, match="ssh connection lost"):
            FirewallKeywords._cleanup_port_forward(cpe, "lan_http")

    def test_propagates_list_failures(self):
        cpe = MagicMock()
        cpe.firewall.list_port_mappings.side_effect = RuntimeError(
            "ssh connection lost"
        )

        with pytest.raises(RuntimeError, match="ssh connection lost"):
            FirewallKeywords._cleanup_port_forward(cpe, "lan_http")


class TestOperatorRemovesPortForward:
    def test_calls_remove_with_given_name(self):
        cpe = MagicMock()
        kw = _kw_with_ctx(cpe=cpe)

        kw.operator_removes_port_forward("lan_http")

        cpe.firewall.remove_port_mapping.assert_called_once_with("lan_http")

    def test_propagates_remove_failure(self):
        cpe = MagicMock()
        cpe.firewall.remove_port_mapping.side_effect = RuntimeError("no such mapping")
        kw = _kw_with_ctx(cpe=cpe)

        with pytest.raises(RuntimeError, match="no such mapping"):
            kw.operator_removes_port_forward("missing")


# ============================================================================
# Issues An HTTP GET Via CPE WAN IP On Port
# ============================================================================


class TestIssuesHttpGetViaCpeWanIp:
    def _ctx(self, reachable: bool) -> FirewallKeywords:
        actor = MagicMock()
        actor.http_client.curl.return_value = reachable
        target = MagicMock()
        target.device_name = "lan"
        cpe = MagicMock()
        cpe.wan_endpoint.get_ipv4_addr.return_value = "10.1.1.22"
        return _kw_with_ctx(wan_client=actor, lan_server=target, cpe=cpe)

    def test_curls_cpe_wan_ip_with_port(self):
        kw = self._ctx(reachable=True)

        kw.issues_http_get_via_cpe_wan("wan_client", "lan_server", 80)

        actor = kw._context["wan_client"]
        cpe = kw._context["cpe"]
        cpe.wan_endpoint.get_ipv4_addr.assert_called_once_with()
        actor.http_client.curl.assert_called_once_with(
            "10.1.1.22", protocol="http", port=80
        )
        assert kw._context["last_http_target"] == "lan_server"
        assert kw._context["last_http_reachable"] is True

    def test_records_unreachable(self):
        kw = self._ctx(reachable=False)

        kw.issues_http_get_via_cpe_wan("wan_client", "lan_server", 80)

        assert kw._context["last_http_reachable"] is False

    def test_raises_when_target_role_unbound(self):
        actor = MagicMock()
        cpe = MagicMock()
        cpe.wan_endpoint.get_ipv4_addr.return_value = "10.1.1.22"
        kw = _kw_with_ctx(wan_client=actor, cpe=cpe)  # no lan_server

        with pytest.raises(AssertionError, match="lan_server"):
            kw.issues_http_get_via_cpe_wan("wan_client", "lan_server", 80)


# ============================================================================
# Admin Adds Egress Deny Rule For To (state-creating; register_teardown)
# ============================================================================


def _ctx_with_egress_deny_actors(
    src_ipv4: str = "192.168.10.234",
    dst_ipv4: str = "172.25.1.2",
) -> FirewallKeywords:
    cpe = MagicMock()
    actor = MagicMock()
    actor.data_plane_endpoint.get_ipv4_addr.return_value = src_ipv4
    target = MagicMock()
    target.data_plane_endpoint.get_ipv4_addr.return_value = dst_ipv4
    return _kw_with_ctx(cpe=cpe, lan_client=actor, wan_blocked=target)


class TestAdminAddsEgressDenyRule:
    def _patch_register_teardown(self, monkeypatch) -> Any:
        mock_rt = MagicMock(name="register_teardown")
        monkeypatch.setattr(fk, "register_teardown", mock_rt)
        return mock_rt

    def test_adds_rule_with_resolved_src_and_dst_cidrs(self, monkeypatch):
        kw = _ctx_with_egress_deny_actors("192.168.10.234", "172.25.1.2")
        self._patch_register_teardown(monkeypatch)

        kw.admin_adds_egress_deny_rule("lan_client", "wan_blocked")

        cpe = kw._context["cpe"]
        chain, rule = cpe.firewall.add_rule.call_args.args
        assert chain == "FORWARD"
        assert isinstance(rule, FirewallRule)
        assert rule.name == "deny_lan_client_to_wan_blocked"
        assert rule.action == "deny"
        assert rule.src_cidr == "192.168.10.234/32"
        assert rule.dst_cidr == "172.25.1.2/32"
        assert rule.protocol == "any"

    def test_registers_teardown_with_cleanup_function(self, monkeypatch):
        kw = _ctx_with_egress_deny_actors()
        mock_rt = self._patch_register_teardown(monkeypatch)

        kw.admin_adds_egress_deny_rule("lan_client", "wan_blocked")

        mock_rt.assert_called_once()
        args, _ = mock_rt.call_args
        description, fn, cpe_arg, rule_name = args
        assert "deny_lan_client_to_wan_blocked" in description
        assert fn is FirewallKeywords._cleanup_egress_deny_rule
        assert cpe_arg is kw._context["cpe"]
        assert rule_name == "deny_lan_client_to_wan_blocked"

    def test_propagates_add_rule_failure(self, monkeypatch):
        kw = _ctx_with_egress_deny_actors()
        kw._context["cpe"].firewall.add_rule.side_effect = RuntimeError(
            "uci commit failed"
        )
        self._patch_register_teardown(monkeypatch)

        with pytest.raises(RuntimeError, match="uci commit failed"):
            kw.admin_adds_egress_deny_rule("lan_client", "wan_blocked")


class TestCleanupEgressDenyRule:
    def test_removes_when_still_present(self):
        cpe = MagicMock()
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

        FirewallKeywords._cleanup_egress_deny_rule(
            cpe, "deny_lan_client_to_wan_blocked"
        )

        cpe.firewall.remove_rule.assert_called_once_with(
            "FORWARD", "deny_lan_client_to_wan_blocked"
        )

    def test_skips_remove_when_already_removed(self):
        cpe = MagicMock()
        cpe.firewall.list_rules.return_value = []

        FirewallKeywords._cleanup_egress_deny_rule(
            cpe, "deny_lan_client_to_wan_blocked"
        )

        cpe.firewall.remove_rule.assert_not_called()

    def test_propagates_real_remove_failures(self):
        cpe = MagicMock()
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

        with pytest.raises(RuntimeError, match="ssh connection lost"):
            FirewallKeywords._cleanup_egress_deny_rule(
                cpe, "deny_lan_client_to_wan_blocked"
            )

    def test_propagates_list_failures(self):
        cpe = MagicMock()
        cpe.firewall.list_rules.side_effect = RuntimeError("ssh connection lost")

        with pytest.raises(RuntimeError, match="ssh connection lost"):
            FirewallKeywords._cleanup_egress_deny_rule(
                cpe, "deny_lan_client_to_wan_blocked"
            )


class TestAdminRemovesEgressDenyRule:
    def test_removes_rule_by_deterministic_name(self):
        cpe = MagicMock()
        kw = _kw_with_ctx(cpe=cpe)

        kw.admin_removes_egress_deny_rule("lan_client", "wan_blocked")

        cpe.firewall.remove_rule.assert_called_once_with(
            "FORWARD", "deny_lan_client_to_wan_blocked"
        )

    def test_propagates_remove_failure(self):
        cpe = MagicMock()
        cpe.firewall.remove_rule.side_effect = RuntimeError("no such rule")
        kw = _kw_with_ctx(cpe=cpe)

        with pytest.raises(RuntimeError, match="no such rule"):
            kw.admin_removes_egress_deny_rule("lan_client", "wan_blocked")


# ============================================================================
# Reboot lifecycle keywords (UC-CPE-FW-05)
# ============================================================================


class TestOperatorRebootsTheCpe:
    def test_calls_device_lifecycle_reset(self):
        cpe = MagicMock()
        kw = _kw_with_ctx(cpe=cpe)

        kw.operator_reboots_the_cpe()

        cpe.device_lifecycle.reset.assert_called_once_with()

    def test_propagates_reset_failure(self):
        cpe = MagicMock()
        cpe.device_lifecycle.reset.side_effect = RuntimeError("console lost")
        kw = _kw_with_ctx(cpe=cpe)

        with pytest.raises(RuntimeError, match="console lost"):
            kw.operator_reboots_the_cpe()

    def test_raises_when_cpe_unbound(self):
        kw = FirewallKeywords()
        with pytest.raises(AssertionError, match="cpe"):
            kw.operator_reboots_the_cpe()


class TestCpeReturnsToServiceWithinSeconds:
    def test_calls_wait_for_boot_with_timeout(self):
        cpe = MagicMock()
        kw = _kw_with_ctx(cpe=cpe)

        kw.cpe_returns_to_service_within_seconds(120)

        cpe.device_lifecycle.wait_for_boot.assert_called_once_with(timeout_s=120)

    def test_propagates_timeout_error(self):
        cpe = MagicMock()
        cpe.device_lifecycle.wait_for_boot.side_effect = TimeoutError(
            "no post-reboot Boot Inform"
        )
        kw = _kw_with_ctx(cpe=cpe)

        with pytest.raises(TimeoutError, match="post-reboot Boot Inform"):
            kw.cpe_returns_to_service_within_seconds(120)

    def test_passes_through_arbitrary_timeout(self):
        cpe = MagicMock()
        kw = _kw_with_ctx(cpe=cpe)

        kw.cpe_returns_to_service_within_seconds(30)

        cpe.device_lifecycle.wait_for_boot.assert_called_once_with(timeout_s=30)


class TestRecoversLanConnectivityWithinSeconds:
    def test_polls_data_plane_endpoint(self):
        device = MagicMock()
        kw = _kw_with_ctx(lan_server=device)

        with patch.object(fk, "wait_for_endpoint_ready") as mock_wait:
            kw.recovers_lan_connectivity_within_seconds("lan_server", 30)
            mock_wait.assert_called_once_with(device.data_plane_endpoint, timeout_s=30)

    def test_propagates_timeout(self):
        device = MagicMock()
        kw = _kw_with_ctx(lan_server=device)

        with patch.object(
            fk,
            "wait_for_endpoint_ready",
            side_effect=TimeoutError("endpoint did not become ready"),
        ):
            with pytest.raises(TimeoutError, match="did not become ready"):
                kw.recovers_lan_connectivity_within_seconds("lan_server", 30)

    def test_raises_when_role_unbound(self):
        kw = FirewallKeywords()
        with pytest.raises(AssertionError, match="lan_server"):
            kw.recovers_lan_connectivity_within_seconds("lan_server", 30)
