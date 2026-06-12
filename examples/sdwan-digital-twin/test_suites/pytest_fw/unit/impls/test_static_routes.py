"""Tests for LinuxStaticRoutesImpl (FRR vtysh static routes)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from sdwan_plugin.devices.impls.frr_router import LinuxStaticRoutesImpl
from testprotocols.models.sdwan_appliance import StaticRoute
from testprotocols.static_routes import StaticRoutes


@pytest.fixture
def device() -> MagicMock:
    return MagicMock()


@pytest.fixture
def impl(device: MagicMock) -> LinuxStaticRoutesImpl:
    return LinuxStaticRoutesImpl(device)


def test_satisfies_protocol(impl: LinuxStaticRoutesImpl) -> None:
    assert isinstance(impl, StaticRoutes)


def test_add_installs_frr_route_and_lists_it(
    impl: LinuxStaticRoutesImpl, device: MagicMock
) -> None:
    route = StaticRoute(
        name="to-lan", destination_cidr="172.16.5.0/24", next_hop="10.0.100.2"
    )
    impl.add_static_route(route)
    cmds = device._run_vtysh.call_args[0][0]
    assert "ip route 172.16.5.0/24 10.0.100.2" in cmds
    assert impl.list_static_routes() == [route]


def test_add_same_name_replaces_previous(
    impl: LinuxStaticRoutesImpl, device: MagicMock
) -> None:
    impl.add_static_route(
        StaticRoute(name="r", destination_cidr="172.16.5.0/24", next_hop="10.0.100.2")
    )
    updated = StaticRoute(
        name="r", destination_cidr="172.16.6.0/24", next_hop="10.0.100.3"
    )
    impl.add_static_route(updated)
    cmds = device._run_vtysh.call_args[0][0]
    assert "no ip route 172.16.5.0/24 10.0.100.2" in cmds
    assert "ip route 172.16.6.0/24 10.0.100.3" in cmds
    assert impl.list_static_routes() == [updated]


def test_remove_uninstalls_and_forgets(
    impl: LinuxStaticRoutesImpl, device: MagicMock
) -> None:
    impl.add_static_route(
        StaticRoute(name="r", destination_cidr="172.16.5.0/24", next_hop="10.0.100.2")
    )
    impl.remove_static_route("r")
    cmds = device._run_vtysh.call_args[0][0]
    assert "no ip route 172.16.5.0/24 10.0.100.2" in cmds
    assert impl.list_static_routes() == []


def test_remove_unknown_name_raises_keyerror(impl: LinuxStaticRoutesImpl) -> None:
    with pytest.raises(KeyError):
        impl.remove_static_route("ghost")


def test_list_returns_copy(impl: LinuxStaticRoutesImpl) -> None:
    impl.add_static_route(
        StaticRoute(name="r", destination_cidr="172.16.5.0/24", next_hop="10.0.100.2")
    )
    listed = impl.list_static_routes()
    listed.clear()
    assert len(impl.list_static_routes()) == 1
