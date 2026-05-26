"""Unit tests for NetworkEndpoint impls (IpInterfaceEndpoint, InventoryDataPlaneEndpoint)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from cpe_plugin.devices.impls.endpoints import (
    InventoryDataPlaneEndpoint,
    IpInterfaceEndpoint,
)


class TestIpInterfaceEndpoint:
    def test_returns_live_ipv4_from_ip_interface(self):
        device = MagicMock()
        device.ip_interface.get_interface_ipv4addr.return_value = "10.1.1.22"

        endpoint = IpInterfaceEndpoint(device, "eth1")

        assert endpoint.get_ipv4_addr() == "10.1.1.22"
        device.ip_interface.get_interface_ipv4addr.assert_called_once_with("eth1")

    def test_passes_configured_interface_name(self):
        device = MagicMock()
        device.ip_interface.get_interface_ipv4addr.return_value = "192.168.1.1"

        IpInterfaceEndpoint(device, "br-lan").get_ipv4_addr()

        device.ip_interface.get_interface_ipv4addr.assert_called_once_with("br-lan")

    def test_propagates_capability_errors(self):
        device = MagicMock()
        device.ip_interface.get_interface_ipv4addr.side_effect = RuntimeError("no link")

        with pytest.raises(RuntimeError, match="no link"):
            IpInterfaceEndpoint(device, "eth1").get_ipv4_addr()


class TestInventoryDataPlaneEndpoint:
    def test_prefers_ipv4_addr(self):
        device = MagicMock()
        device.config = {
            "name": "wan1",
            "ipv4_addr": "172.25.1.2",
            "ipaddr": "192.168.55.10",
        }

        assert InventoryDataPlaneEndpoint(device).get_ipv4_addr() == "172.25.1.2"

    def test_falls_back_to_ipaddr(self):
        device = MagicMock()
        device.config = {"name": "lan", "ipaddr": "192.168.55.8"}

        assert InventoryDataPlaneEndpoint(device).get_ipv4_addr() == "192.168.55.8"

    def test_raises_when_neither_field_present(self):
        device = MagicMock()
        device.config = {"name": "broken"}
        device.device_name = "broken"

        with pytest.raises(RuntimeError, match="no ipv4_addr or ipaddr"):
            InventoryDataPlaneEndpoint(device).get_ipv4_addr()

    def test_returns_string_form(self):
        device = MagicMock()
        device.config = {"ipv4_addr": "10.0.0.1"}

        result = InventoryDataPlaneEndpoint(device).get_ipv4_addr()
        assert isinstance(result, str)
