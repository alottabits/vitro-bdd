"""Tests for LinuxSdwanPolicyImpl typed uplink selection (thin PBR translation)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from sdwan_plugin.devices.impls.frr_router import LinuxSdwanPolicyImpl
from testprotocols.models.sdwan_appliance import (
    FlowMatch,
    RuleProtocol,
    SteeringScope,
    UplinkSelectionRule,
    UplinkSelectionSettings,
)
from testprotocols.models.wan_edge import SLAPolicy
from testprotocols.sdwan_policy_manager import SdwanPolicyManager


@pytest.fixture
def device() -> MagicMock:
    dev = MagicMock()
    dev._wan_gateways = {"wan1": "10.10.1.2", "wan2": "10.10.2.2"}
    dev._lan_interface = "eth-lan"
    return dev


@pytest.fixture
def impl(device: MagicMock) -> LinuxSdwanPolicyImpl:
    return LinuxSdwanPolicyImpl(device)


def test_satisfies_protocol(impl: LinuxSdwanPolicyImpl) -> None:
    assert isinstance(impl, SdwanPolicyManager)


def test_set_uplink_selection_translates_to_pbr(
    impl: LinuxSdwanPolicyImpl, device: MagicMock
) -> None:
    rule = UplinkSelectionRule(
        name="steer-dns",
        scope=SteeringScope.INTERNET,
        match=FlowMatch(dst_cidr="198.51.100.4/32"),
        preferred_uplink="wan2",
    )
    impl.set_uplink_selection([rule])
    cmds = device._run_vtysh.call_args[0][0]
    assert "pbr-map steer-dns seq 10" in cmds
    assert " match dst-ip 198.51.100.4/32" in cmds
    assert " set nexthop 10.10.2.2" in cmds
    assert impl.get_uplink_selection() == [rule]


def test_set_replaces_previous_rules(
    impl: LinuxSdwanPolicyImpl, device: MagicMock
) -> None:
    first = UplinkSelectionRule(
        name="old",
        scope=SteeringScope.OVERLAY,
        match=FlowMatch(dst_cidr="203.0.113.9/32"),
        preferred_uplink="wan1",
    )
    second = UplinkSelectionRule(
        name="new",
        scope=SteeringScope.OVERLAY,
        match=FlowMatch(dst_cidr="203.0.113.8/32"),
        preferred_uplink="wan2",
    )
    impl.set_uplink_selection([first])
    impl.set_uplink_selection([second])
    flat = " ".join(
        " ".join(call[0][0]) for call in device._run_vtysh.call_args_list
    )
    assert "no pbr-map old" in flat
    assert impl.get_uplink_selection() == [second]


def test_unsupported_match_dimensions_raise(impl: LinuxSdwanPolicyImpl) -> None:
    rule = UplinkSelectionRule(
        name="src-constrained",
        scope=SteeringScope.INTERNET,
        match=FlowMatch(src_cidr="192.0.2.0/24", dst_cidr="198.51.100.4/32"),
        preferred_uplink="wan2",
    )
    with pytest.raises(NotImplementedError, match="dst_cidr"):
        impl.set_uplink_selection([rule])


def test_multiple_rules_not_yet_composable(impl: LinuxSdwanPolicyImpl) -> None:
    def mk(name: str) -> UplinkSelectionRule:
        return UplinkSelectionRule(
            name=name,
            scope=SteeringScope.INTERNET,
            match=FlowMatch(dst_cidr="198.51.100.4/32"),
            preferred_uplink="wan2",
        )

    with pytest.raises(NotImplementedError, match="single"):
        impl.set_uplink_selection([mk("a"), mk("b")])


def test_get_default_uplink_maps_gateway_to_label(
    impl: LinuxSdwanPolicyImpl, device: MagicMock
) -> None:
    device.execute_command.return_value = "default via 10.10.2.2 dev eth-wan2"
    assert impl.get_default_uplink() == "wan2"
    device.execute_command.assert_called_with("ip route show default")


def test_set_default_uplink_replaces_default_route(
    impl: LinuxSdwanPolicyImpl, device: MagicMock
) -> None:
    impl.set_default_uplink("wan1")
    device.execute_command.assert_called_with("ip route replace default via 10.10.1.2")


def test_set_default_uplink_rejects_unknown_name(impl: LinuxSdwanPolicyImpl) -> None:
    with pytest.raises(ValueError):
        impl.set_default_uplink("wan9")


def test_get_sla_policies_reads_device_store(
    impl: LinuxSdwanPolicyImpl, device: MagicMock
) -> None:
    gold = SLAPolicy(name="gold", max_latency_ms=100.0, max_jitter_ms=20.0, max_loss_percent=1.0)
    device._sla_policies = {"gold": gold}
    assert impl.get_sla_policies() == [gold]


def test_uplink_selection_settings_snapshot(
    impl: LinuxSdwanPolicyImpl, device: MagicMock
) -> None:
    device.execute_command.return_value = "default via 10.10.1.2 dev eth-wan1"
    impl.set_active_active_vpn(True)
    settings = impl.get_uplink_selection_settings()
    assert settings == UplinkSelectionSettings(
        default_uplink="wan1", load_balancing_enabled=False, active_active_vpn=True
    )
    assert device.execute_command.call_count == 1
