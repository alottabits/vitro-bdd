"""Tests for LinuxBgpImpl (FRR vtysh BGP)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from sdwan_plugin.devices.impls.frr_router import LinuxBgpImpl
from testprotocols.bgp import Bgp
from testprotocols.models.sdwan_appliance import (
    BgpConfig,
    BgpNeighbor,
    BgpPeerStatus,
    BgpSessionState,
)
from testprotocols.models.wan_edge import RouteEntry


@pytest.fixture
def device() -> MagicMock:
    dev = MagicMock()
    dev._extract_json.side_effect = lambda s: s
    return dev


@pytest.fixture
def impl(device: MagicMock) -> LinuxBgpImpl:
    return LinuxBgpImpl(device)


def _config() -> BgpConfig:
    return BgpConfig(
        enabled=True,
        as_number=65000,
        neighbors=[BgpNeighbor(peer_ip="192.168.10.20", remote_as=65010)],
        advertised_networks=["10.0.100.0/24"],
    )


def test_satisfies_protocol(impl: LinuxBgpImpl) -> None:
    assert isinstance(impl, Bgp)


def test_set_config_builds_frr_router_bgp(impl: LinuxBgpImpl, device: MagicMock) -> None:
    impl.set_bgp_config(_config())
    cmds = device._run_vtysh.call_args[0][0]
    assert "router bgp 65000" in cmds
    assert " neighbor 192.168.10.20 remote-as 65010" in cmds
    assert "  network 10.0.100.0/24" in cmds
    assert impl.get_bgp_config() == _config()


def test_reconfigure_tears_down_previous_process(
    impl: LinuxBgpImpl, device: MagicMock
) -> None:
    impl.set_bgp_config(_config())
    impl.set_bgp_config(BgpConfig(enabled=True, as_number=65001))
    cmds = device._run_vtysh.call_args[0][0]
    assert "no router bgp 65000" in cmds
    assert "router bgp 65001" in cmds


def test_disable_removes_process(impl: LinuxBgpImpl, device: MagicMock) -> None:
    impl.set_bgp_config(_config())
    impl.set_bgp_config(BgpConfig(enabled=False, as_number=65000))
    cmds = device._run_vtysh.call_args[0][0]
    assert "no router bgp 65000" in cmds
    assert "router bgp 65000" not in cmds[cmds.index("no router bgp 65000") + 1 :]


def test_get_config_default_when_never_set(impl: LinuxBgpImpl) -> None:
    config = impl.get_bgp_config()
    assert config.enabled is False
    assert config.neighbors == []


def test_get_bgp_neighbors_parses_frr_summary(
    impl: LinuxBgpImpl, device: MagicMock
) -> None:
    device.execute_command.return_value = json.dumps(
        {
            "ipv4Unicast": {
                "peers": {
                    "192.168.10.20": {
                        "remoteAs": 65010,
                        "state": "Established",
                        "pfxRcd": 3,
                    },
                    "192.168.10.30": {"remoteAs": 65020, "state": "OpenSent"},
                }
            }
        }
    )
    peers = {p.peer_ip: p for p in impl.get_bgp_neighbors()}
    assert peers["192.168.10.20"] == BgpPeerStatus(
        peer_ip="192.168.10.20",
        remote_as=65010,
        state=BgpSessionState.ESTABLISHED,
        prefixes_received=3,
    )
    assert peers["192.168.10.30"].state is BgpSessionState.OPEN_SENT
    assert peers["192.168.10.30"].prefixes_received is None


def test_get_learned_routes_parses_frr_route_json(
    impl: LinuxBgpImpl, device: MagicMock
) -> None:
    device.execute_command.return_value = json.dumps(
        {
            "172.16.5.0/24": [
                {
                    "metric": 0,
                    "nexthops": [
                        {"ip": "192.168.10.20", "interfaceName": "eth-lan"}
                    ],
                }
            ]
        }
    )
    assert impl.get_learned_routes() == [
        RouteEntry(
            destination="172.16.5.0/24",
            gateway="192.168.10.20",
            interface="eth-lan",
            metric=0,
        )
    ]
