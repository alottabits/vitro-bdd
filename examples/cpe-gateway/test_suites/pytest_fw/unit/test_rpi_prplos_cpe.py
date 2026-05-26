"""Unit tests for the RpiPrplosCpe driver.

Plan Phase 3. First test asserts structural satisfaction of
testprotocols.devices.cpe.CpeDevice — that's the minimum the driver
must do (every required capability namespace is present after
__init__). Real boot orchestration (UCI commands, ACS-registration
wait) is covered by later tests in Tasks 16–20.
"""

from argparse import Namespace

import pytest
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


def _status(last_boot=None, online=True):
    """Build a CpeConnectionStatus with the only field we care about set."""
    from testprotocols.models.tr069 import CpeConnectionStatus

    return CpeConnectionStatus(online=online, last_boot_time=last_boot)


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
        c for c in console.execute_command.call_args_list if c.args[0] == "reboot"
    ]
    assert len(reboot_calls) == 1


def test_boot_hook_waits_until_lastBoot_is_after_reboot_timestamp(monkeypatch):
    """Full-boot semantic: capture the wall-clock moment we issue
    `reboot`; only declare success when the ACS reports a Boot Inform
    with a later timestamp."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe
    from cpe_plugin.devices.impls import lifecycle

    driver, console = _booted_driver()

    # Freeze the "reboot issued at" timestamp so we control the comparison.
    # The baseline is now captured inside the lifecycle impl, so patch
    # ``lifecycle.datetime`` (not the driver module).
    fixed_now = datetime(2026, 5, 18, 15, 32, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(
        lifecycle,
        "datetime",
        type("FakeDT", (), {"now": staticmethod(lambda *_a, **_k: fixed_now)}),
    )

    pre_reboot = fixed_now - timedelta(minutes=30)  # stale
    post_reboot = fixed_now + timedelta(seconds=70)  # fresh — after the reboot moment

    acs = MagicMock()
    acs.tr069_server.get_cpe_connection_status.side_effect = [
        _status(last_boot=pre_reboot),  # first poll — still stale
        _status(last_boot=pre_reboot),  # second poll — still stale
        _status(last_boot=post_reboot),  # third poll — fresh Boot Inform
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
        c for c in console.execute_command.call_args_list if c.args[0] == "reboot"
    ]
    assert len(reboot_calls) == 1
    # No pre-reboot baseline read — just 3 polls
    assert acs.tr069_server.get_cpe_connection_status.call_count == 3


def test_boot_hook_does_not_declare_success_against_stale_record(monkeypatch):
    """Regression for the 'declared success against stale pre-reboot record'
    bug: if last_boot_time stays older than the reboot moment, the boot
    hook must keep polling until timeout."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe
    from cpe_plugin.devices.impls import lifecycle

    driver, console = _booted_driver()

    fixed_now = datetime(2026, 5, 18, 15, 32, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(
        lifecycle,
        "datetime",
        type("FakeDT", (), {"now": staticmethod(lambda *_a, **_k: fixed_now)}),
    )

    # last_boot_time stays in the past forever — the stale pre-reboot record.
    stale = fixed_now - timedelta(minutes=30)
    acs = MagicMock()
    acs.tr069_server.get_cpe_connection_status.return_value = _status(last_boot=stale)
    device_manager = MagicMock()
    device_manager.get_device_by_type.return_value = acs

    monkeypatch.setattr(rpi_prplos_cpe.time, "sleep", lambda *_a, **_k: None)
    monkeypatch.setattr(lifecycle, "_REBOOT_SETTLE_S", 0.0)
    monkeypatch.setattr(lifecycle, "_DEFAULT_WAIT_TIMEOUT_S", 0.05)
    monkeypatch.setattr(lifecycle, "_ACS_REG_POLL_S", 0.005)

    with patch.object(rpi_prplos_cpe, "open_console", return_value=console):
        driver._console = None
        with pytest.raises(TimeoutError, match="post-reboot Boot Inform"):
            driver.vitro_device_boot(
                config=driver._config,
                cmdline_args=driver._cmdline_args,
                device_manager=device_manager,
            )


def test_boot_hook_activates_console_after_successful_reboot(monkeypatch):
    """After re-registration is confirmed, the boot hook must nudge the
    prplOS console past 'Please press Enter to activate this console'
    so the next execute_command isn't silently eaten."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe
    from cpe_plugin.devices.impls import lifecycle

    driver, console = _booted_driver()

    fixed_now = datetime(2026, 5, 18, 16, 0, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(
        lifecycle,
        "datetime",
        type("FakeDT", (), {"now": staticmethod(lambda *_a, **_k: fixed_now)}),
    )

    acs = MagicMock()
    acs.tr069_server.get_cpe_connection_status.return_value = _status(
        last_boot=fixed_now + timedelta(seconds=60),
    )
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

    # An Enter (empty sendline) was sent to wake the activate-console prompt.
    # _booted_driver()'s console is a MagicMock so sendline is recorded.
    sendline_calls = [c for c in console.sendline.call_args_list if c.args == ("",)]
    assert len(sendline_calls) >= 1, (
        "boot hook should have sent a newline to advance past "
        "'Please press Enter to activate this console'"
    )
    # And it expected the shell prompt to come back
    assert console.expect.called
    # And it re-applied the lost terminal settings
    stty_calls = [
        c for c in console.execute_command.call_args_list if "stty" in c.args[0]
    ]
    assert len(stty_calls) >= 1, "boot hook should re-apply stty after reboot"


def test_boot_hook_works_for_first_time_cpe_without_prior_record(monkeypatch):
    """First-time CPE: no prior record (last_boot_time None at first
    poll) — the timestamp-based comparison still works because once
    the post-reboot Boot Inform lands, last_boot_time will be a real
    datetime that's clearly later than the reboot moment."""
    from datetime import datetime, timedelta, timezone
    from unittest.mock import MagicMock, patch
    from cpe_plugin.devices import rpi_prplos_cpe
    from cpe_plugin.devices.impls import lifecycle

    driver, console = _booted_driver()

    fixed_now = datetime(2026, 5, 18, 15, 32, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(
        lifecycle,
        "datetime",
        type("FakeDT", (), {"now": staticmethod(lambda *_a, **_k: fixed_now)}),
    )
    post_reboot = fixed_now + timedelta(seconds=60)

    acs = MagicMock()
    acs.tr069_server.get_cpe_connection_status.side_effect = [
        _status(last_boot=None),  # first poll — never informed before
        _status(last_boot=None),  # second poll — still hasn't
        _status(last_boot=post_reboot),  # third poll — first ever Boot Inform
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

    assert acs.tr069_server.get_cpe_connection_status.call_count == 3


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
