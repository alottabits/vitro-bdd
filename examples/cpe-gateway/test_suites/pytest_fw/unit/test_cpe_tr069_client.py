"""Unit tests for the iCWMPD Tr069Client implementation."""

from unittest.mock import MagicMock

from testprotocols.tr069_client import Tr069Client


def _client(execute_returns=""):
    """Construct an IcwmpdTr069Client with a mocked parent device."""
    from cpe_plugin.devices.impls.cpe_tr069 import IcwmpdTr069Client

    device = MagicMock()
    if isinstance(execute_returns, list):
        device.execute_command.side_effect = execute_returns
    else:
        device.execute_command.return_value = execute_returns
    return device, IcwmpdTr069Client(device)


def test_satisfies_tr069_client_protocol():
    _, client = _client()
    assert isinstance(client, Tr069Client)


def test_get_id_reads_uci_cwmp_cpe_userid():
    device, client = _client("00E04C-RPi4prplOS-1000000045048244\n")
    cid = client.get_id()
    assert cid == "00E04C-RPi4prplOS-1000000045048244"
    device.execute_command.assert_called_once_with("uci get cwmp.cpe.userid")


def test_get_id_caches_after_first_call():
    """Once cached, subsequent calls don't round-trip to the device."""
    device, client = _client("00E04C-RPi4prplOS-1000000045048244\n")
    client.get_id()
    client.get_id()
    client.get_id()
    assert device.execute_command.call_count == 1


def test_force_inform_invokes_ubus_tr069_inform():
    device, client = _client('{"status": 1, "info": "Session started"}\n')
    client.force_inform()
    device.execute_command.assert_called_once_with("ubus call tr069 inform")


def test_is_tr069_connected_true_when_status_says_connected():
    _, client = _client('{"status": "Connected", "lastInform": "2026-05-18T..."}')
    assert client.is_tr069_connected() is True


def test_is_tr069_connected_false_when_status_says_disconnected():
    _, client = _client('{"status": "Disconnected"}')
    assert client.is_tr069_connected() is False


def test_get_tr069_log_returns_log_lines():
    _, client = _client(
        "Mon May 18 12:00:00 cwmp: Inform sent\n"
        "Mon May 18 12:00:05 icwmpd: GetParameterValues received\n"
    )
    log = client.get_tr069_log()
    assert len(log) == 2
    assert any("Inform sent" in line for line in log)
