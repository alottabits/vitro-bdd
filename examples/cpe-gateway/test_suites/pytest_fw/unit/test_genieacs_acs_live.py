"""Live integration smoke for the GenieacsAcs driver.

Plan Task 14. Marked ``@pytest.mark.live`` so unit-only runs skip it.
Requires the cpe-gateway raikou compose to be up AND the CPE to have
informed at least once. Run via:

    pytest test_suites/pytest_fw/unit/test_genieacs_acs_live.py -v -m live
"""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path

import pytest


def _acs_config_from_inventory() -> dict:
    """Look up the `acs` device entry in vitro_config/inventory.json.

    Bypasses pytest-vitro's device_manager because this smoke test doesn't
    want the full plugin lifecycle (no Inform polling, no CPE boot wait —
    we just want to verify the GenieacsAcs driver can talk to the NBI).
    """
    inventory = Path(__file__).resolve().parents[3] / "vitro_config" / "inventory.json"
    data = json.loads(inventory.read_text())
    devices = data["cpe-gateway"]["devices"]
    return next(d for d in devices if d["name"] == "acs")


@pytest.mark.live
def test_list_cpes_against_live_acs():
    """``list_cpes()`` against the real NBI returns at least our test CPE."""
    from cpe_plugin.devices.genieacs_acs import GenieacsAcs

    config = _acs_config_from_inventory()
    cmdline = Namespace(save_console_logs="")
    acs = GenieacsAcs.__new__(GenieacsAcs)  # skip the SSH-console open
    GenieacsAcs.__init__(acs, config, cmdline)

    ids = acs.tr069_server.list_cpes()
    assert isinstance(ids, list)
    assert "00E04C-RPi4prplOS-1000000045048244" in ids, (
        f"expected the RPi prplOS CPE to be registered; got {ids!r}"
    )
    acs.tr069_server.close()


@pytest.mark.live
def test_get_cpe_connection_status_returns_populated_dataclass():
    """``get_cpe_connection_status`` returns a fully-populated dataclass.

    Useful in live demos to show how to ask "is this CPE online and
    what's its software version" via Python.
    """
    from testprotocols.models.tr069 import CpeConnectionStatus
    from cpe_plugin.devices.genieacs_acs import GenieacsAcs

    config = _acs_config_from_inventory()
    cmdline = Namespace(save_console_logs="")
    acs = GenieacsAcs.__new__(GenieacsAcs)
    GenieacsAcs.__init__(acs, config, cmdline)

    status = acs.tr069_server.get_cpe_connection_status(
        "00E04C-RPi4prplOS-1000000045048244"
    )
    assert isinstance(status, CpeConnectionStatus)
    assert status.cached_manufacturer is not None
    assert status.cached_serial_number == "1000000045048244"
    assert status.last_inform_time is not None
    acs.tr069_server.close()


@pytest.mark.live
def test_gpv_returns_device_info_serial():
    """End-to-end GPV: queries Device.DeviceInfo.SerialNumber on the live CPE.

    Real 3s post-task settle is kept — GenieACS needs that wait between
    the connection_request-triggered task and the GET, otherwise the
    GET races the CPE's response and returns an empty projection.
    """
    from cpe_plugin.devices.genieacs_acs import GenieacsAcs

    config = _acs_config_from_inventory()
    cmdline = Namespace(save_console_logs="")
    acs = GenieacsAcs.__new__(GenieacsAcs)
    GenieacsAcs.__init__(acs, config, cmdline)

    out = acs.tr069_server.GPV(
        "Device.DeviceInfo.SerialNumber",
        cpe_id="00E04C-RPi4prplOS-1000000045048244",
    )
    assert out, f"GPV returned empty list; out={out!r}"
    serial = next(
        (r["value"] for r in out if r["key"] == "Device.DeviceInfo.SerialNumber"),
        None,
    )
    assert serial == "1000000045048244", (
        f"expected serial 1000000045048244, got {serial!r}"
    )
    acs.tr069_server.close()
