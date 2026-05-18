"""Unit tests for the RpiPrplosCpe driver.

Plan Phase 3. First test asserts structural satisfaction of
testprotocols.devices.cpe.CpeDevice — that's the minimum the driver
must do (every required capability namespace is present after
__init__). Real boot orchestration (UCI commands, ACS-registration
wait) is covered by later tests in Tasks 16–20.
"""

from argparse import Namespace

from testprotocols.devices.cpe import CpeDevice


def test_rpi_prplos_cpe_satisfies_cpe_device_archetype():
    """isinstance(driver, CpeDevice) must hold after __init__.

    CpeDevice (testprotocols.devices.cpe) requires a large surface:
    tr069_client, device_management, device_lifecycle, hw_console,
    the whole wifi_* family, ip_interface, ip_routing, firewall,
    nat, conntrack, firewall_zones, ntp_client. Capabilities not
    exercised by any UC are satisfied with _NotImplementedStub
    instances that raise on first method call — the runtime-checkable
    Protocol's isinstance check only verifies attribute *presence*.
    """
    from cpe_plugin.devices.rpi_prplos_cpe import RpiPrplosCpe

    config = {
        "name": "cpe",
        "type": "linux_cpe",
        "connection_type": "local_cmd",
        "conn_cmd": ["picocom -b 115200 /dev/ttyUSB0"],
        "lan_iface": "br-lan",
        "wan_iface": "eth1",
        "cwmp_device_id": "00E04C-RPi4prplOS-1000000045048244",
    }
    cmdline = Namespace(save_console_logs="")

    driver = RpiPrplosCpe.__new__(RpiPrplosCpe)  # bypass __init__'s super().connect
    RpiPrplosCpe.__init__(driver, config, cmdline)

    assert isinstance(driver, CpeDevice), (
        "RpiPrplosCpe missing one or more CpeDevice attributes "
        "(see testprotocols.devices.cpe.CpeDevice for the full list)"
    )


def test_cpe_driver_exposes_firewall_directly_not_via_routes():
    """Per the console-only scope addendum we dropped the routes
    mechanism: cpe.firewall is the UciFirewall directly, no
    cpe.uci.firewall indirection."""
    from cpe_plugin.devices.impls.uci import UciFirewall
    from cpe_plugin.devices.rpi_prplos_cpe import RpiPrplosCpe

    config = {
        "name": "cpe",
        "type": "linux_cpe",
        "connection_type": "local_cmd",
        "conn_cmd": ["picocom -b 115200 /dev/ttyUSB0"],
        "lan_iface": "br-lan",
        "wan_iface": "eth1",
        "cwmp_device_id": "00E04C-RPi4prplOS-1000000045048244",
    }
    driver = RpiPrplosCpe.__new__(RpiPrplosCpe)
    RpiPrplosCpe.__init__(driver, config, Namespace(save_console_logs=""))

    assert isinstance(driver.firewall, UciFirewall)
    # No routes attribute, no .uci namespace
    assert not hasattr(driver, "routes")
    assert not hasattr(driver, "uci")
    assert not hasattr(driver, "tr069")
