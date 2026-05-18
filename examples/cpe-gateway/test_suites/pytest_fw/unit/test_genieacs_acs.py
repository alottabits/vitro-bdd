"""Unit tests for the GenieacsAcs driver.

Plan Phase 2. The first test asserts structural satisfaction of
testprotocols.devices.infra.AcsDevice — that's the minimum the driver
must do (every required capability namespace is present after __init__).
Subsequent tests mock `httpx.Client` and assert the GenieACS NBI request
shape (URL endpoint, JSON body) for each RPC.
"""

from argparse import Namespace
from unittest.mock import MagicMock, patch

from testprotocols.devices.infra import AcsDevice


def _server(acs_url="http://acs:7557", cpe_id="CPE-1"):
    """Construct a GenieacsTr069Server with a minimal fake device."""
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    device = MagicMock(_acs_url=acs_url)
    s = GenieacsTr069Server(device)
    s._default_cpe_id = cpe_id  # tests pass cpe_id explicitly anyway
    return s


def _last_post(mock_httpx_client):
    """Return (url, json_body) of the most recent httpx.Client.post call."""
    call = mock_httpx_client.return_value.post.call_args
    url = call.args[0] if call.args else call.kwargs.get("url")
    body = call.kwargs.get("json")
    return url, body


def test_genieacs_acs_satisfies_acs_device_archetype():
    """isinstance(driver, AcsDevice) must hold once __init__ completes.

    runtime_checkable Protocols only check attribute presence — the
    method signatures themselves are verified by the type checker, not
    at runtime. So this test catches the "driver forgot to attach one of
    tr069_server / pcap / file_transfer / packet_filter" class of bug.
    """
    from cpe_plugin.devices.genieacs_acs import GenieacsAcs

    config = {
        "name": "acs",
        "connection_type": "authenticated_ssh",
        "ipaddr": "192.168.55.11",
        "port": 22,
        "username": "root",
        "password": "bigfoot1",
        "ipv4_addr": "172.25.1.40",
        "nbi_url": "http://172.25.1.40:7557",
    }
    cmdline = Namespace(save_console_logs="")

    driver = GenieacsAcs.__new__(GenieacsAcs)  # bypass __init__'s super().connect
    GenieacsAcs.__init__(driver, config, cmdline)

    assert isinstance(driver, AcsDevice), (
        "GenieacsAcs missing one or more AcsDevice attributes "
        "(expected: tr069_server, pcap, file_transfer, packet_filter)"
    )


# ---------------------------------------------------------------------------
# Task 10: GPV / SPV / AddObject / DelObject / Reboot
# ---------------------------------------------------------------------------


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_gpv_posts_getParameterValues_task_then_fetches_device(mock_client_cls):
    """GPV posts a getParameterValues task with connection_request, sleeps,
    then GETs /devices?query=... to read the populated values."""
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [])
    mock_client.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [{
            "_id": "CPE-1",
            "Device": {
                "DeviceInfo": {
                    "SerialNumber": {"_value": "SN42", "_type": "xsd:string"},
                },
            },
        }],
    )

    server = _server()
    with patch("cpe_plugin.devices.impls.genieacs.time.sleep"):  # no real delay in tests
        out = server.GPV("Device.DeviceInfo.SerialNumber", cpe_id="CPE-1")

    post_url, post_body = _last_post(mock_client_cls)
    assert "/devices/CPE-1/tasks" in post_url
    assert "connection_request=" in post_url
    assert post_body["name"] == "getParameterValues"
    assert post_body["parameterNames"] == ["Device.DeviceInfo.SerialNumber"]

    # Output shape matches testprotocols.tr069_server contract:
    # list[dict[str, str|int|bool]] — list of {key, value, type} triples.
    assert isinstance(out, list) and out
    assert any(
        row.get("key", "").endswith("SerialNumber") and row.get("value") == "SN42"
        for row in out
    )


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_gpv_accepts_list_of_parameter_names(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [])
    mock_client.get.return_value = MagicMock(status_code=200, json=lambda: [{}])

    server = _server()
    with patch("cpe_plugin.devices.impls.genieacs.time.sleep"):
        server.GPV(
            ["Device.DeviceInfo.SerialNumber", "Device.DeviceInfo.ModelName"],
            cpe_id="CPE-1",
        )

    _, body = _last_post(mock_client_cls)
    assert body["parameterNames"] == [
        "Device.DeviceInfo.SerialNumber",
        "Device.DeviceInfo.ModelName",
    ]


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_spv_posts_setParameterValues_task(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [{}])

    server = _server()
    rc = server.SPV(
        {"Device.WiFi.SSID.1.SSID": "test-net"},
        cpe_id="CPE-1",
    )

    url, body = _last_post(mock_client_cls)
    assert "/devices/CPE-1/tasks" in url
    assert body["name"] == "setParameterValues"
    # Boardfarm encodes as [[name, value], ...] tuples
    assert body["parameterValues"][0] == ["Device.WiFi.SSID.1.SSID", "test-net"]
    assert rc == 0


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_spv_accepts_list_of_dicts(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [{}])

    server = _server()
    server.SPV(
        [
            {"Device.WiFi.SSID.1.SSID": "net-a"},
            {"Device.WiFi.SSID.2.SSID": "net-b"},
        ],
        cpe_id="CPE-1",
    )

    _, body = _last_post(mock_client_cls)
    assert body["parameterValues"] == [
        ["Device.WiFi.SSID.1.SSID", "net-a"],
        ["Device.WiFi.SSID.2.SSID", "net-b"],
    ]


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_add_object_posts_addObject_task(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [])

    server = _server()
    server.AddObject("Device.Firewall.Chain.1.Rule.", cpe_id="CPE-1")

    url, body = _last_post(mock_client_cls)
    assert "/devices/CPE-1/tasks" in url
    assert body["name"] == "addObject"
    assert body["objectName"] == "Device.Firewall.Chain.1.Rule."


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_del_object_posts_deleteObject_task(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [])

    server = _server()
    server.DelObject("Device.Firewall.Chain.1.Rule.5.", cpe_id="CPE-1")

    url, body = _last_post(mock_client_cls)
    assert "/devices/CPE-1/tasks" in url
    assert body["name"] == "deleteObject"
    assert body["objectName"] == "Device.Firewall.Chain.1.Rule.5."


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_reboot_posts_reboot_task_with_commandKey(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [])

    server = _server()
    server.Reboot(CommandKey="post-fw-update", cpe_id="CPE-1")

    url, body = _last_post(mock_client_cls)
    assert "/devices/CPE-1/tasks" in url
    assert body["name"] == "reboot"
    assert body["commandKey"] == "post-fw-update"


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_reboot_uses_default_commandKey_when_omitted(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [])

    server = _server()
    server.Reboot(cpe_id="CPE-1")  # default CommandKey="reboot" per Tr069Server

    _, body = _last_post(mock_client_cls)
    assert body["commandKey"] == "reboot"
