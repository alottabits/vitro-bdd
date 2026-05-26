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
        json=lambda: [
            {
                "_id": "CPE-1",
                "Device": {
                    "DeviceInfo": {
                        "SerialNumber": {"_value": "SN42", "_type": "xsd:string"},
                    },
                },
            }
        ],
    )

    server = _server()
    with patch(
        "cpe_plugin.devices.impls.genieacs.time.sleep"
    ):  # no real delay in tests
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


# ---------------------------------------------------------------------------
# Task 11: remaining RPCs (GPN, ScheduleInform, Download, provision)
# GPA / SPA / FactoryReset / GetRPCMethods stay NotImplementedError per boardfarm.
# ---------------------------------------------------------------------------


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_gpn_posts_refreshObject_task(mock_client_cls):
    """GPN: GenieACS doesn't expose CWMP GPN directly via NBI; the
    equivalent is the `refreshObject` task — POSTs it, then reads back
    the populated subtree from the device record (Phase 0 probe pattern)."""
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [])
    mock_client.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [
            {
                "_id": "CPE-1",
                "Device": {
                    "DeviceInfo": {
                        "SerialNumber": {
                            "_value": "SN42",
                            "_writable": False,
                            "_type": "xsd:string",
                        },
                        "Manufacturer": {
                            "_value": "PrplFnd",
                            "_writable": False,
                            "_type": "xsd:string",
                        },
                    },
                },
            }
        ],
    )

    server = _server()
    with patch("cpe_plugin.devices.impls.genieacs.time.sleep"):
        out = server.GPN("Device.DeviceInfo", next_level=True, cpe_id="CPE-1")

    url, body = _last_post(mock_client_cls)
    assert "/devices/CPE-1/tasks" in url
    assert body["name"] == "refreshObject"
    assert body["objectName"] == "Device.DeviceInfo"

    # Returns name + writable per leaf (CWMP GPN shape)
    names = {r["name"] for r in out}
    assert "Device.DeviceInfo.SerialNumber" in names
    assert "Device.DeviceInfo.Manufacturer" in names


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_schedule_inform_immediate_posts_gpv_to_wake_cpe(mock_client_cls):
    """ScheduleInform(0): GenieACS has no scheduleInform task; boardfarm's
    workaround is to fire a connection-request immediately via any task
    (it uses a GPV on DeviceInfo.SoftwareVersion)."""
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [{}])

    server = _server()
    out = server.ScheduleInform(DelaySeconds=0, cpe_id="CPE-1")

    _, body = _last_post(mock_client_cls)
    assert body["name"] == "getParameterValues"
    assert "Device.DeviceInfo.SoftwareVersion" in body["parameterNames"]
    assert out and out[0]["key"] == "ScheduleInform"
    assert out[0]["value"] == "1"


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_schedule_inform_delayed_writes_periodicInformTime(mock_client_cls):
    """ScheduleInform(>0): boardfarm writes PeriodicInformTime via SPV
    so the next periodic Inform fires at ~now+DelaySeconds."""
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [{}])

    server = _server()
    server.ScheduleInform(DelaySeconds=120, cpe_id="CPE-1")

    _, body = _last_post(mock_client_cls)
    assert body["name"] == "setParameterValues"
    pairs = body["parameterValues"]
    assert any(p[0] == "Device.ManagementServer.PeriodicInformTime" for p in pairs)


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_download_posts_download_task_with_full_kwargs(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [{}])

    server = _server()
    server.Download(
        url="http://tftp/firmware.img",
        filetype="3 Vendor Configuration File",
        filesize=2048,
        username="dl-user",
        password="dl-pass",
        commandkey="fw-2026-05-18",
        delayseconds=5,
        cpe_id="CPE-1",
    )

    _, body = _last_post(mock_client_cls)
    assert body["name"] == "download"
    assert body["fileType"] == "3 Vendor Configuration File"
    assert body["url"] == "http://tftp/firmware.img"
    assert body["fileSize"] == 2048
    assert body["username"] == "dl-user"
    assert body["password"] == "dl-pass"
    assert body["commandKey"] == "fw-2026-05-18"
    assert body["delaySeconds"] == 5
    assert body["fileName"] == "firmware.img"


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_provision_cpe_via_tr069_dispatches_each_api_call(mock_client_cls):
    """provision_cpe_via_tr069 iterates a list of {method: params} dicts
    and dispatches each one — boardfarm parity."""
    mock_client = mock_client_cls.return_value
    mock_client.post.return_value = MagicMock(status_code=202, json=lambda: [{}])

    server = _server()
    server.provision_cpe_via_tr069(
        [
            {"SPV": [{"Device.WiFi.SSID.1.SSID": "lab"}]},
            {"Reboot": [{}]},
        ],
        cpe_id="CPE-1",
    )

    post_task_names = [
        c.kwargs["json"]["name"] for c in mock_client.post.call_args_list
    ]
    assert post_task_names == ["setParameterValues", "reboot"]


# ---------------------------------------------------------------------------
# Task 12: ACS-state methods (list_cpes, delete_cpe_record, get_cpe_connection_status)
# ---------------------------------------------------------------------------


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_list_cpes_returns_ids_from_devices_endpoint(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [{"_id": "CPE-1"}, {"_id": "CPE-2"}],
    )

    server = _server()
    ids = server.list_cpes()

    assert ids == ["CPE-1", "CPE-2"]
    call_url = mock_client.get.call_args.args[0]
    assert call_url.endswith("/devices")


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_list_cpes_with_criteria_passes_query_param(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.get.return_value = MagicMock(status_code=200, json=lambda: [])

    server = _server()
    server.list_cpes(criteria={"_lastInform": {"$gt": "2026-01-01"}})

    call_url = mock_client.get.call_args.args[0]
    assert "query=" in call_url
    assert "_lastInform" in call_url  # URL-encoded chars are fine


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_delete_cpe_record_issues_DELETE_on_devices_id(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.delete.return_value = MagicMock(status_code=200)

    server = _server()
    assert server.delete_cpe_record("CPE-1") is True

    call_url = mock_client.delete.call_args.args[0]
    assert call_url.endswith("/devices/CPE-1")


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_delete_cpe_record_returns_false_on_404(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.delete.return_value = MagicMock(status_code=404)

    server = _server()
    assert server.delete_cpe_record("UNKNOWN") is False


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_get_cpe_connection_status_returns_dataclass(mock_client_cls):
    from testprotocols.models.tr069 import CpeConnectionStatus

    mock_client = mock_client_cls.return_value
    mock_client.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [
            {
                "_id": "CPE-1",
                "_lastInform": "2026-05-18T12:00:05.369Z",
                "_lastBoot": "2026-05-18T11:55:00.000Z",
                "Device": {
                    "DeviceInfo": {
                        "Manufacturer": {"_value": "PrplFoundation"},
                        "ModelName": {"_value": "RPi4prplOS"},
                        "SerialNumber": {"_value": "SN42"},
                        "HardwareVersion": {"_value": "Rev1"},
                        "SoftwareVersion": {"_value": "prplOS-4.0.3"},
                    },
                },
            }
        ],
    )

    server = _server()
    status = server.get_cpe_connection_status("CPE-1")

    assert isinstance(status, CpeConnectionStatus)
    assert status.cached_manufacturer == "PrplFoundation"
    assert status.cached_model == "RPi4prplOS"
    assert status.cached_serial_number == "SN42"
    assert status.cached_hardware_version == "Rev1"
    assert status.cached_software_version == "prplOS-4.0.3"
    # last_inform_time / last_boot_time are parsed into datetimes
    assert status.last_inform_time is not None
    assert status.last_inform_time.year == 2026
    assert status.last_boot_time is not None
    assert status.last_boot_time.minute == 55  # 11:55:00 from the mock


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_get_cpe_connection_status_online_when_inform_recent(mock_client_cls):
    from datetime import datetime, timezone

    mock_client = mock_client_cls.return_value
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    mock_client.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [{"_id": "CPE-1", "_lastInform": now_iso, "Device": {}}],
    )

    server = _server()
    status = server.get_cpe_connection_status("CPE-1")
    assert status.online is True


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_get_cpe_connection_status_falls_back_to_deviceId_header(mock_client_cls):
    """When Device.DeviceInfo.* leaves are unpopulated (CPE didn't include
    them in its Inform's parameter list), fall back to the _deviceId
    fields GenieACS captures from the Inform header. Reflects real
    behaviour observed on the prplOS RPi testbed."""
    mock_client = mock_client_cls.return_value
    mock_client.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [
            {
                "_id": "00E04C-RPi4prplOS-1000000045048244",
                "_lastInform": "2026-05-18T12:00:00.000Z",
                "_deviceId": {
                    "_Manufacturer": "prpl Foundation",
                    "_OUI": "00E04C",
                    "_ProductClass": "RPi4prplOS",
                    "_SerialNumber": "1000000045048244",
                },
                "Device": {"DeviceInfo": {"_object": True}},  # leaves empty
            }
        ],
    )

    server = _server()
    status = server.get_cpe_connection_status("00E04C-RPi4prplOS-1000000045048244")
    assert status.cached_manufacturer == "prpl Foundation"
    assert status.cached_model == "RPi4prplOS"
    assert status.cached_serial_number == "1000000045048244"
    # Leaves not in _deviceId stay None
    assert status.cached_hardware_version is None
    assert status.cached_software_version is None


@patch("cpe_plugin.devices.impls.genieacs.httpx.Client")
def test_get_cpe_connection_status_offline_when_inform_stale(mock_client_cls):
    mock_client = mock_client_cls.return_value
    mock_client.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [
            {
                "_id": "CPE-1",
                "_lastInform": "2020-01-01T00:00:00.000Z",
                "Device": {},
            }
        ],
    )

    server = _server()
    status = server.get_cpe_connection_status("CPE-1")
    assert status.online is False


def test_gpa_spa_factoryreset_getrpcmethods_raise_notimplementederror():
    """Per the boardfarm reference these are NotImplementedError; documented as such."""
    import pytest

    server = _server()
    for call in (
        lambda: server.GPA("Device.X", cpe_id="CPE-1"),
        lambda: server.SPA({"Device.X": "1"}, cpe_id="CPE-1"),
        lambda: server.FactoryReset(cpe_id="CPE-1"),
        lambda: server.GetRPCMethods(cpe_id="CPE-1"),
    ):
        with pytest.raises(NotImplementedError):
            call()
