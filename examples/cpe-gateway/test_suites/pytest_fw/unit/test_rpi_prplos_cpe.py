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


def _booted_driver(cpe_id: str = "00E04C-RPi4prplOS-1000000045048244"):
    """Construct an RpiPrplosCpe with a mocked open_console and a
    pre-cached Tr069Client id so the boot hook doesn't round-trip
    through the (mocked) console for `uci get cwmp.cpe.userid`.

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
    }
    driver = RpiPrplosCpe.__new__(RpiPrplosCpe)
    RpiPrplosCpe.__init__(driver, config, Namespace(save_console_logs=""))
    mock_console = MagicMock()
    driver._console = mock_console
    # Skip the uci-get round-trip in boot-hook tests by pre-caching the id.
    driver.tr069_client._cached_id = cpe_id
    return driver, mock_console


def test_boot_hook_reboots_even_without_acs(monkeypatch):
    """No ACS in inventory: still issue the reboot (clean-slate semantic),
    then sleep enough for the CPE to come back. Scenarios that need ACS
    state will fail later with their own clear DeviceNotFoundError."""
    from unittest.mock import MagicMock, patch
    from vitro.exceptions import DeviceNotFoundError
    from cpe_plugin.devices import rpi_prplos_cpe

    driver, console = _booted_driver()
    device_manager = MagicMock()
    device_manager.get_device_by_type.side_effect = DeviceNotFoundError("no ACS")

    monkeypatch.setattr(rpi_prplos_cpe.time, "sleep", lambda *_a, **_k: None)

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        driver._console = None
        driver.vitro_device_boot(
            config=driver._config,
            cmdline_args=driver._cmdline_args,
            device_manager=device_manager,
        )

    assert driver._console is console
    reboot_calls = [
        c for c in console.execute_command.call_args_list
        if c.args[0] == "reboot"
    ]
    assert len(reboot_calls) == 1


def test_boot_hook_always_reboots_then_waits_for_re_registration(monkeypatch):
    """Full-boot semantic: issue reboot unconditionally, then wait for the
    CPE to re-register. The settle-sleep is mocked; polling resolves on
    the second call."""
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe

    driver, console = _booted_driver()
    acs = MagicMock()
    # During the post-settle poll loop: first call returns missing,
    # second returns present. The settle-sleep happens before either.
    acs.tr069_server.list_cpes.side_effect = [
        [],                                            # post-settle, still booting
        ["00E04C-RPi4prplOS-1000000045048244"],        # re-registered
    ]
    device_manager = MagicMock()
    device_manager.get_device_by_type.return_value = acs

    monkeypatch.setattr(rpi_prplos_cpe.time, "sleep", lambda *_a, **_k: None)

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        driver._console = None
        driver.vitro_device_boot(
            config=driver._config,
            cmdline_args=driver._cmdline_args,
            device_manager=device_manager,
        )

    # `reboot` issued exactly once (always, regardless of prior state)
    reboot_calls = [
        c for c in console.execute_command.call_args_list
        if c.args[0] == "reboot"
    ]
    assert len(reboot_calls) == 1
    assert acs.tr069_server.list_cpes.call_count == 2


def test_boot_hook_reboots_even_when_cpe_was_already_registered(monkeypatch):
    """Pre-existing CPE record in the ACS doesn't short-circuit the reboot —
    full boot is always clean-slate. This is the behaviour distinction
    from --skip-boot."""
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe

    driver, console = _booted_driver()
    acs = MagicMock()
    # Always shows our CPE — including before the reboot.
    acs.tr069_server.list_cpes.return_value = [
        "00E04C-RPi4prplOS-1000000045048244",
    ]
    device_manager = MagicMock()
    device_manager.get_device_by_type.return_value = acs

    monkeypatch.setattr(rpi_prplos_cpe.time, "sleep", lambda *_a, **_k: None)

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        driver._console = None
        driver.vitro_device_boot(
            config=driver._config,
            cmdline_args=driver._cmdline_args,
            device_manager=device_manager,
        )

    reboot_calls = [
        c for c in console.execute_command.call_args_list
        if c.args[0] == "reboot"
    ]
    assert len(reboot_calls) == 1, "full-boot must reboot even when already registered"


def test_boot_hook_raises_timeout_when_cpe_never_re_registers(monkeypatch):
    """If list_cpes never shows the CPE within the post-reboot timeout,
    raise so the session fails loudly."""
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe

    driver, console = _booted_driver()
    acs = MagicMock()
    acs.tr069_server.list_cpes.return_value = []  # never re-registers
    device_manager = MagicMock()
    device_manager.get_device_by_type.return_value = acs

    monkeypatch.setattr(rpi_prplos_cpe.time, "sleep", lambda *_a, **_k: None)
    # Cap the polling to a tight loop for the test
    monkeypatch.setattr(rpi_prplos_cpe, "_REBOOT_SETTLE_S", 0.0)
    monkeypatch.setattr(rpi_prplos_cpe, "_ACS_REG_TIMEOUT_S", 0.1)
    monkeypatch.setattr(rpi_prplos_cpe, "_ACS_REG_POLL_S", 0.01)

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        driver._console = None
        with pytest.raises(TimeoutError, match="re-register"):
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
