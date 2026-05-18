"""Substrate Linux container drivers — WAN host and LAN client.

These two drivers ship just enough surface to satisfy
``testprotocols.devices.wan.WanServerDevice`` and
``testprotocols.devices.client.LanClientDevice`` respectively, plus
the ``execute_command`` shell-out the UC step defs actually use
(``curl``, ``python3 -m http.server``, ``ip addr show``, etc.). All
capability namespaces (ip_interface, dhcp_client, http_*, dns_*,
iperf_*, pcap, nmap_scanner, packet_filter, etc.) are
``_NotImplementedStub`` instances — the runtime-checkable Protocol's
isinstance check only verifies attribute presence; calls raise
NotImplementedError pointing at the missing capability by name.

Per the console-only scope addendum: the actual UCs in this example
drive LAN/WAN via plain ``execute_command``-based shell calls, not via
the rich Protocol surface. If a future UC needs e.g. iperf_client,
swap the stub for a real implementation; the isinstance check keeps
the contract.
"""

from __future__ import annotations

import logging
from argparse import Namespace
from typing import ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect

from ._connect import close_console, open_console

logger = logging.getLogger(__name__)


class _NotImplementedStub:
    """Attribute-presence stub for substrate capabilities out of v1 scope."""

    def __init__(self, capability_name: str) -> None:
        self._capability_name = capability_name

    def __getattr__(self, item: str):
        if item.startswith("_"):
            raise AttributeError(item)
        raise NotImplementedError(
            f"{self._capability_name}.{item} not implemented in cpe-gateway example "
            f"(console-only scope; use execute_command for shell-level work)"
        )


# ---------------------------------------------------------------------------
# WanServer driver
# ---------------------------------------------------------------------------


class WanServer(VitroDevice):
    """WAN-side Linux container driver (HTTP/iperf/DNS endpoint).

    Satisfies ``testprotocols.devices.wan.WanServerDevice``. The actual
    UCs use the container's lighttpd (already running on port 80) and
    plain ``curl`` shell-outs — no need for the rich Protocol surface.
    """

    device_type: ClassVar[str] = "linux_wan_server"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None

        # WanServerDevice capability stubs
        self.ip_interface   = _NotImplementedStub("ip_interface")
        self.ip_routing     = _NotImplementedStub("ip_routing")
        self.dhcp_client    = _NotImplementedStub("dhcp_client")
        self.http_client    = _NotImplementedStub("http_client")
        self.http_server    = _NotImplementedStub("http_server")
        self.dns_client     = _NotImplementedStub("dns_client")
        self.iperf_client   = _NotImplementedStub("iperf_client")
        self.iperf_server   = _NotImplementedStub("iperf_server")
        self.pcap           = _NotImplementedStub("pcap")
        self.ntp_client     = _NotImplementedStub("ntp_client")
        self.nmap_scanner   = _NotImplementedStub("nmap_scanner")
        self.file_transfer  = _NotImplementedStub("file_transfer")
        self.snmp_client    = _NotImplementedStub("snmp_client")
        self.packet_filter  = _NotImplementedStub("packet_filter")
        self.nat            = _NotImplementedStub("nat")
        self.conntrack      = _NotImplementedStub("conntrack")

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        logger.info("%s booted (SSH on mgmt console open)", self.device_name)

    @hookimpl(tryfirst=True)
    def vitro_skip_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        logger.info("%s skip-boot (console open)", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        logger.info("%s configure (noop)", self.device_name)

    def close(self) -> None:
        close_console(self._console)
        self._console = None

    def execute_command(self, cmd: str, timeout: int = -1) -> str:
        if self._console is None:
            raise RuntimeError(f"{self.device_name}: not connected")
        return self._console.execute_command(cmd, timeout=timeout)


# ---------------------------------------------------------------------------
# LanClient driver
# ---------------------------------------------------------------------------


class LanClient(VitroDevice):
    """LAN-side Linux container driver (HTTP client, traffic source).

    Satisfies ``testprotocols.devices.client.LanClientDevice``. The
    actual UCs use the container's curl and a stood-up
    ``python3 -m http.server`` — no need for the rich Protocol surface.
    """

    device_type: ClassVar[str] = "linux_lan_client"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None

        # LanClientDevice capability stubs
        self.ip_interface     = _NotImplementedStub("ip_interface")
        self.ip_routing       = _NotImplementedStub("ip_routing")
        self.dhcp_client      = _NotImplementedStub("dhcp_client")
        self.http_client      = _NotImplementedStub("http_client")
        self.http_server      = _NotImplementedStub("http_server")
        self.dns_client       = _NotImplementedStub("dns_client")
        self.iperf_client     = _NotImplementedStub("iperf_client")
        self.iperf_server     = _NotImplementedStub("iperf_server")
        self.pcap             = _NotImplementedStub("pcap")
        self.upnp_client      = _NotImplementedStub("upnp_client")
        self.multicast_client = _NotImplementedStub("multicast_client")
        self.ntp_client       = _NotImplementedStub("ntp_client")
        self.nmap_scanner     = _NotImplementedStub("nmap_scanner")
        self.file_transfer    = _NotImplementedStub("file_transfer")
        self.packet_filter    = _NotImplementedStub("packet_filter")
        self.arp_client       = _NotImplementedStub("arp_client")
        self.vlan_client      = _NotImplementedStub("vlan_client")

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        logger.info("%s booted (SSH on mgmt console open)", self.device_name)

    @hookimpl(tryfirst=True)
    def vitro_skip_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        logger.info("%s skip-boot (console open)", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        logger.info("%s configure (noop)", self.device_name)

    def close(self) -> None:
        close_console(self._console)
        self._console = None

    def execute_command(self, cmd: str, timeout: int = -1) -> str:
        if self._console is None:
            raise RuntimeError(f"{self.device_name}: not connected")
        return self._console.execute_command(cmd, timeout=timeout)
