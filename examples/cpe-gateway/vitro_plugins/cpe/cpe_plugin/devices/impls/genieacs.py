"""Per-capability implementations for the GenieACS-backed ACS driver.

Ports the GenieACS NBI REST + RPC logic from
``boardfarm/boardfarm3/devices/genie_acs.py`` (class ``GenieAcsNBI``,
lines 44–498). The boardfarm class hierarchy doesn't translate
(boardfarm's ``LinuxDevice`` becomes vitro's ``VitroDevice``;
boardfarm's ``ACSNBI`` template becomes the per-method signatures in
``testprotocols.tr069_server.Tr069Server``) so we adapt rather than
subclass.

Method signatures match ``testprotocols.tr069_server.Tr069Server``
exactly — re-read that file before changing any signature.

Methods that are unimplemented in the boardfarm reference (GPA, SPA,
FactoryReset, GetRPCMethods) stay ``NotImplementedError`` with a clear
message; AddObject / DelObject / GPN we implement here because the
demo's "Python access to the CPE via the ACS" story needs them.

Tasks 10–13 of the plan fill in the bodies; this file is the Task 9
skeleton — enough stub surface for ``isinstance(driver, AcsDevice)``
to pass.
"""

from __future__ import annotations

from typing import Any

from testprotocols.models.tr069 import CpeConnectionStatus


class GenieacsTr069Server:
    """Implements ``testprotocols.tr069_server.Tr069Server`` over the GenieACS NBI."""

    def __init__(self, device: Any) -> None:
        self._device = device

    # ---- CWMP RPCs (Task 10) -----------------------------------------
    def GPV(self, param, timeout=None, cpe_id=None):
        raise NotImplementedError("Task 10")

    def SPV(self, param_value, timeout=None, cpe_id=None) -> int:
        raise NotImplementedError("Task 10")

    def AddObject(self, param, param_key="", cpe_id=None):
        raise NotImplementedError("Task 10")

    def DelObject(self, param, param_key="", cpe_id=None):
        raise NotImplementedError("Task 10")

    def Reboot(self, CommandKey="reboot", cpe_id=None):
        raise NotImplementedError("Task 10")

    # ---- CWMP RPCs (Task 11) -----------------------------------------
    def GPA(self, param: str, cpe_id=None):
        raise NotImplementedError(
            "GPA: not implemented in the boardfarm reference; add when needed"
        )

    def SPA(
        self,
        param,
        notification_param: bool = True,
        access_param: bool = False,
        access_list=None,
        cpe_id=None,
    ):
        raise NotImplementedError(
            "SPA: not implemented in the boardfarm reference; add when needed"
        )

    def FactoryReset(self, cpe_id=None):
        raise NotImplementedError(
            "FactoryReset: not implemented in the boardfarm reference"
        )

    def GPN(self, param: str, next_level: bool, timeout=None, cpe_id=None):
        raise NotImplementedError("Task 11")

    def ScheduleInform(self, CommandKey="Test", DelaySeconds=20, cpe_id=None):
        raise NotImplementedError("Task 11")

    def GetRPCMethods(self, cpe_id=None):
        raise NotImplementedError(
            "GetRPCMethods: not implemented in the boardfarm reference"
        )

    def Download(
        self,
        url: str,
        filetype: str = "1 Firmware Upgrade Image",
        targetfilename: str = "",
        filesize: int = 200,
        username: str = "",
        password: str = "",
        commandkey: str = "",
        delayseconds: int = 10,
        successurl: str = "",
        failureurl: str = "",
        cpe_id=None,
    ):
        raise NotImplementedError("Task 11")

    def provision_cpe_via_tr069(self, tr069provision_api_list, cpe_id):
        raise NotImplementedError("Task 11")

    # ---- ACS-side state (Task 12) ------------------------------------
    def list_cpes(self, criteria=None):
        raise NotImplementedError("Task 12")

    def delete_cpe_record(self, cpe_id: str) -> bool:
        raise NotImplementedError("Task 12")

    def get_cpe_connection_status(self, cpe_id: str) -> CpeConnectionStatus:
        raise NotImplementedError("Task 12")


class HostPacketFilter:
    """Stub for the ACS host's iptables firewall. Task 13 fills bodies.

    AcsDevice requires ``packet_filter`` of type ``PacketFilter`` — we
    won't actually drive the ACS host's firewall in any UC, so methods
    raise NotImplementedError with a clear message rather than ship a
    fake-but-untested impl.
    """

    def __init__(self, device: Any) -> None:
        self._device = device

    def add_rule(self, chain, rule, position=None):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def remove_rule(self, chain, name):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def list_rules(self, chain):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def get_rule(self, chain, name):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def flush_chain(self, chain):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def set_default_policy(self, chain, policy):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def get_default_policy(self, chain):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def get_rule_counters(self, chain, name):
        raise NotImplementedError("Task 13 — not exercised by any UC")


class TcpdumpCapture:
    """Stub for tcpdump on the ACS host. Task 13 fills bodies."""

    def __init__(self, device: Any) -> None:
        self._device = device

    def start_tcpdump(
        self, interface, port=None, output_file="pkt_capture.pcap",
        filters=None, additional_filters="",
    ):
        raise NotImplementedError("Task 13")

    def stop_tcpdump(self, process_id):
        raise NotImplementedError("Task 13")

    def tshark_read_pcap(self, fname, additional_args=None, timeout=30, rm_pcap=False):
        raise NotImplementedError("Task 13")


class ScpFileTransfer:
    """Stub for SCP file transfer from the ACS host. Task 13 fills bodies."""

    def __init__(self, device: Any) -> None:
        self._device = device

    def delete_file(self, filename):
        raise NotImplementedError("Task 13")

    def scp_device_file_to_local(self, local_path, source_path):
        raise NotImplementedError("Task 13")
