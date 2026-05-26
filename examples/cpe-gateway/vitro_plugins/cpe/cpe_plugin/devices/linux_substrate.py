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
from typing import Any, ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect

from ._connect import close_console, open_console
from .impls.http_client import CurlHttpClientImpl
from .impls.network_probe import NcNetworkProbeImpl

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


class WanServerCliRoute:
    """CLI transport route for WanServer.

    Holds the route-scoped capability impls. Attributes are typed as
    ``Any`` because runtime impls and ``_NotImplementedStub`` instances
    are both legal here; the structural-isinstance check at registration
    time is what verifies they satisfy the matching protocol shape.
    """

    ip_interface: Any
    ip_routing: Any
    dhcp_client: Any
    http_client: Any
    http_server: Any
    dns_client: Any
    iperf_client: Any
    iperf_server: Any
    pcap: Any
    ntp_client: Any
    nmap_scanner: Any
    file_transfer: Any
    snmp_client: Any
    packet_filter: Any
    nat: Any
    conntrack: Any
    network_probe: Any


class WanServer(VitroDevice):
    """WAN-side Linux container driver (HTTP/iperf/DNS endpoint).

    Satisfies ``testprotocols.devices.wan.WanServerDevice``. The actual
    UCs use the container's lighttpd (already running on port 80) and
    plain ``curl`` shell-outs — no need for the rich Protocol surface.
    """

    device_type: ClassVar[str] = "linux_wan_server"
    routes: ClassVar[tuple[str, ...]] = ("cli",)
    default_route: ClassVar[str] = "cli"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None

        self.cli = WanServerCliRoute()

        # WanServerDevice capability stubs / real impls
        self.cli.ip_interface = _NotImplementedStub("ip_interface")
        self.cli.ip_routing = _NotImplementedStub("ip_routing")
        self.cli.dhcp_client = _NotImplementedStub("dhcp_client")
        self.cli.http_client = CurlHttpClientImpl(self)
        self.cli.http_server = _NotImplementedStub("http_server")
        self.cli.dns_client = _NotImplementedStub("dns_client")
        self.cli.iperf_client = _NotImplementedStub("iperf_client")
        self.cli.iperf_server = _NotImplementedStub("iperf_server")
        self.cli.pcap = _NotImplementedStub("pcap")
        self.cli.ntp_client = _NotImplementedStub("ntp_client")
        self.cli.nmap_scanner = _NotImplementedStub("nmap_scanner")
        self.cli.file_transfer = _NotImplementedStub("file_transfer")
        self.cli.snmp_client = _NotImplementedStub("snmp_client")
        self.cli.packet_filter = _NotImplementedStub("packet_filter")
        self.cli.nat = _NotImplementedStub("nat")
        self.cli.conntrack = _NotImplementedStub("conntrack")
        self.cli.network_probe = NcNetworkProbeImpl(self)

        # Default-route aliasing — single source of truth: default_route
        default = getattr(self, self.default_route)
        self.ip_interface = default.ip_interface
        self.ip_routing = default.ip_routing
        self.dhcp_client = default.dhcp_client
        self.http_client = default.http_client
        self.http_server = default.http_server
        self.dns_client = default.dns_client
        self.iperf_client = default.iperf_client
        self.iperf_server = default.iperf_server
        self.pcap = default.pcap
        self.ntp_client = default.ntp_client
        self.nmap_scanner = default.nmap_scanner
        self.file_transfer = default.file_transfer
        self.snmp_client = default.snmp_client
        self.packet_filter = default.packet_filter
        self.nat = default.nat
        self.conntrack = default.conntrack
        self.network_probe = default.network_probe

    def get_data_plane_ipv4_addr(self) -> str:
        """Return the IPv4 address a peer would use to reach this WAN host.

        Reads the data-plane address from inventory metadata held inside
        the driver — preferring ``ipv4_addr`` (rtr-wan data plane) over
        ``ipaddr`` (which is typically the management bridge).
        """
        ip = self._config.get("ipv4_addr") or self._config.get("ipaddr")
        if not ip:
            raise RuntimeError(
                f"{self.device_name}: no ipv4_addr or ipaddr in inventory entry"
            )
        return str(ip)

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(
            self._config, self._cmdline_args, name=self.device_name
        )
        logger.info("%s booted (SSH on mgmt console open)", self.device_name)

    @hookimpl(tryfirst=True)
    def vitro_skip_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(
            self._config, self._cmdline_args, name=self.device_name
        )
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


class LanClientCliRoute:
    """CLI transport route for LanClient.

    See ``WanServerCliRoute`` for the rationale on ``Any``-typed slots.
    """

    ip_interface: Any
    ip_routing: Any
    dhcp_client: Any
    http_client: Any
    http_server: Any
    dns_client: Any
    iperf_client: Any
    iperf_server: Any
    pcap: Any
    upnp_client: Any
    multicast_client: Any
    ntp_client: Any
    nmap_scanner: Any
    file_transfer: Any
    packet_filter: Any
    arp_client: Any
    vlan_client: Any
    network_probe: Any


class LanClient(VitroDevice):
    """LAN-side Linux container driver (HTTP client, traffic source).

    Satisfies ``testprotocols.devices.client.LanClientDevice``. The
    actual UCs use the container's curl and a stood-up
    ``python3 -m http.server`` — no need for the rich Protocol surface.
    """

    device_type: ClassVar[str] = "linux_lan_client"
    routes: ClassVar[tuple[str, ...]] = ("cli",)
    default_route: ClassVar[str] = "cli"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None

        self.cli = LanClientCliRoute()

        # LanClientDevice capability stubs / real impls
        self.cli.ip_interface = _NotImplementedStub("ip_interface")
        self.cli.ip_routing = _NotImplementedStub("ip_routing")
        self.cli.dhcp_client = _NotImplementedStub("dhcp_client")
        self.cli.http_client = CurlHttpClientImpl(self)
        self.cli.http_server = _NotImplementedStub("http_server")
        self.cli.dns_client = _NotImplementedStub("dns_client")
        self.cli.iperf_client = _NotImplementedStub("iperf_client")
        self.cli.iperf_server = _NotImplementedStub("iperf_server")
        self.cli.pcap = _NotImplementedStub("pcap")
        self.cli.upnp_client = _NotImplementedStub("upnp_client")
        self.cli.multicast_client = _NotImplementedStub("multicast_client")
        self.cli.ntp_client = _NotImplementedStub("ntp_client")
        self.cli.nmap_scanner = _NotImplementedStub("nmap_scanner")
        self.cli.file_transfer = _NotImplementedStub("file_transfer")
        self.cli.packet_filter = _NotImplementedStub("packet_filter")
        self.cli.arp_client = _NotImplementedStub("arp_client")
        self.cli.vlan_client = _NotImplementedStub("vlan_client")
        self.cli.network_probe = NcNetworkProbeImpl(self)

        # Default-route aliasing — single source of truth: default_route
        default = getattr(self, self.default_route)
        self.ip_interface = default.ip_interface
        self.ip_routing = default.ip_routing
        self.dhcp_client = default.dhcp_client
        self.http_client = default.http_client
        self.http_server = default.http_server
        self.dns_client = default.dns_client
        self.iperf_client = default.iperf_client
        self.iperf_server = default.iperf_server
        self.pcap = default.pcap
        self.upnp_client = default.upnp_client
        self.multicast_client = default.multicast_client
        self.ntp_client = default.ntp_client
        self.nmap_scanner = default.nmap_scanner
        self.file_transfer = default.file_transfer
        self.packet_filter = default.packet_filter
        self.arp_client = default.arp_client
        self.vlan_client = default.vlan_client
        self.network_probe = default.network_probe

    def get_data_plane_ipv4_addr(self) -> str:
        """Return the IPv4 address a peer would use to reach this LAN client.

        For the cpe-gateway LAN client the data plane is the bridge-side
        DHCP-assigned address; if inventory doesn't pre-declare it,
        ``ipaddr`` (the management address) is used as a fallback so the
        method always has something concrete to return.
        """
        ip = self._config.get("ipv4_addr") or self._config.get("ipaddr")
        if not ip:
            raise RuntimeError(
                f"{self.device_name}: no ipv4_addr or ipaddr in inventory entry"
            )
        return str(ip)

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(
            self._config, self._cmdline_args, name=self.device_name
        )
        logger.info("%s booted (SSH on mgmt console open)", self.device_name)

    @hookimpl(tryfirst=True)
    def vitro_skip_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(
            self._config, self._cmdline_args, name=self.device_name
        )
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
