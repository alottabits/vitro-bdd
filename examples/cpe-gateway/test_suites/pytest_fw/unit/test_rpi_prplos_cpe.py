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


# ---------------------------------------------------------------------------
# Task 20: vitro_device_boot — wait-for-ACS-registration + reboot-if-stale
# ---------------------------------------------------------------------------


def _booted_driver():
    """Construct an RpiPrplosCpe with a mocked open_console.

    Returns (driver, mock_console). The driver's _console is set as
    if vitro_device_boot had completed the console-open step.
    """
    from unittest.mock import MagicMock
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
    mock_console = MagicMock()
    driver._console = mock_console
    return driver, mock_console


def test_boot_hook_skips_acs_wait_when_no_acs_in_inventory(monkeypatch):
    """When the testbed has no ACS device, the boot hook degrades gracefully:
    open console, log a warning, return. UCs that don't touch ACS still
    work; UCs that do will fail later with their own clear error."""
    from unittest.mock import MagicMock, patch
    from vitro.exceptions import DeviceNotFoundError
    from cpe_plugin.devices import rpi_prplos_cpe

    driver, console = _booted_driver()
    device_manager = MagicMock()
    device_manager.get_device_by_type.side_effect = DeviceNotFoundError("no ACS")

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        # Re-trigger boot to exercise the post-console branch.
        driver._console = None
        driver.vitro_device_boot(
            config=driver._config,
            cmdline_args=driver._cmdline_args,
            device_manager=device_manager,
        )

    # Console was opened
    assert driver._console is console
    # No reboot was issued (no execute_command at all on the console)
    assert console.execute_command.call_count == 0


def test_boot_hook_no_op_when_cpe_already_registered():
    """ACS already lists our cwmp_device_id → no reboot, just return."""
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe

    driver, console = _booted_driver()
    acs = MagicMock()
    acs.tr069_server.list_cpes.return_value = [
        "OTHER-CPE",
        "00E04C-RPi4prplOS-1000000045048244",
    ]
    device_manager = MagicMock()
    device_manager.get_device_by_type.return_value = acs

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        driver._console = None
        driver.vitro_device_boot(
            config=driver._config,
            cmdline_args=driver._cmdline_args,
            device_manager=device_manager,
        )

    acs.tr069_server.list_cpes.assert_called_once()
    # No `reboot` command sent
    assert not any(
        c.args[0] == "reboot"
        for c in console.execute_command.call_args_list
    )


def test_boot_hook_reboots_when_cpe_not_registered(monkeypatch):
    """ACS doesn't know about our cwmp_device_id → issue `reboot` via
    the console, then poll list_cpes until the CPE registers."""
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe

    driver, console = _booted_driver()
    acs = MagicMock()
    # First poll: missing. Subsequent polls: present.
    acs.tr069_server.list_cpes.side_effect = [
        [],                                            # initial check
        [],                                            # after reboot — still booting
        ["00E04C-RPi4prplOS-1000000045048244"],        # registered
    ]
    device_manager = MagicMock()
    device_manager.get_device_by_type.return_value = acs

    # No real sleeps in unit tests
    monkeypatch.setattr(rpi_prplos_cpe.time, "sleep", lambda *_a, **_k: None)

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        driver._console = None
        driver.vitro_device_boot(
            config=driver._config,
            cmdline_args=driver._cmdline_args,
            device_manager=device_manager,
        )

    # `reboot` command issued exactly once
    reboot_calls = [
        c for c in console.execute_command.call_args_list
        if c.args[0] == "reboot"
    ]
    assert len(reboot_calls) == 1
    # list_cpes was polled until the CPE registered
    assert acs.tr069_server.list_cpes.call_count == 3


def test_boot_hook_raises_timeout_when_cpe_never_registers(monkeypatch):
    """If list_cpes never shows the CPE within the registration timeout,
    raise so the test session fails loudly instead of running scenarios
    against an unreachable CPE."""
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe

    driver, console = _booted_driver()
    acs = MagicMock()
    acs.tr069_server.list_cpes.return_value = []  # never registers
    device_manager = MagicMock()
    device_manager.get_device_by_type.return_value = acs

    monkeypatch.setattr(rpi_prplos_cpe.time, "sleep", lambda *_a, **_k: None)
    # Cap the polling to a tight loop for the test
    monkeypatch.setattr(rpi_prplos_cpe, "_ACS_REG_TIMEOUT_S", 0.1)
    monkeypatch.setattr(rpi_prplos_cpe, "_ACS_REG_POLL_S", 0.01)

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        driver._console = None
        with pytest.raises(TimeoutError, match="register"):
            driver.vitro_device_boot(
                config=driver._config,
                cmdline_args=driver._cmdline_args,
                device_manager=device_manager,
            )


def test_skip_boot_hook_does_not_query_acs():
    """vitro_skip_boot opens the console and returns — no ACS check,
    no reboot. For when the testbed was already brought up earlier."""
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe

    driver, console = _booted_driver()
    device_manager = MagicMock()

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        driver._console = None
        driver.vitro_skip_boot(
            config=driver._config,
            cmdline_args=driver._cmdline_args,
            device_manager=device_manager,
        )

    device_manager.get_device_by_type.assert_not_called()
    assert console.execute_command.call_count == 0


import pytest  # placed at the bottom to keep early test definitions clean
