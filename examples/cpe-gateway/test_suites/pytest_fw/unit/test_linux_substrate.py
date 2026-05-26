"""Unit tests for the substrate Linux container drivers (WanServer, LanClient)."""

from argparse import Namespace

from testprotocols.devices.client import LanClientDevice
from testprotocols.devices.wan import WanServerDevice


_SSH_CONFIG = {
    "connection_type": "authenticated_ssh",
    "ipaddr": "192.168.55.10",
    "port": 22,
    "username": "root",
    "password": "bigfoot1",
}


def test_wan_server_satisfies_wan_server_device_archetype():
    from cpe_plugin.devices.linux_substrate import WanServer

    config = {"name": "wan", "type": "linux_wan_server", **_SSH_CONFIG}
    driver = WanServer.__new__(WanServer)
    WanServer.__init__(driver, config, Namespace(save_console_logs=""))

    assert isinstance(driver, WanServerDevice)


def test_lan_client_satisfies_lan_client_device_archetype():
    from cpe_plugin.devices.linux_substrate import LanClient

    config = {
        "name": "lan",
        "type": "linux_lan_client",
        **_SSH_CONFIG,
        "ipaddr": "192.168.55.8",
    }
    driver = LanClient.__new__(LanClient)
    LanClient.__init__(driver, config, Namespace(save_console_logs=""))

    assert isinstance(driver, LanClientDevice)
