"""Unit tests for the GenieacsAcs driver.

Plan Phase 2. The first test asserts structural satisfaction of
testprotocols.devices.infra.AcsDevice — that's the minimum the driver
must do (every required capability namespace is present after __init__).
Real RPC behaviour is covered by later tests in Tasks 10–13 that mock
httpx and assert the GenieACS NBI request shape.
"""

from argparse import Namespace

from testprotocols.devices.infra import AcsDevice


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
