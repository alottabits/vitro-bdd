"""Driver for the GenieACS Auto-Configuration Server.

Structurally satisfies ``testprotocols.devices.infra.AcsDevice``. The
TR-069 NBI (REST task queue at ``/devices/{id}/tasks``) is the
driver-internal transport for the ``tr069_server`` capability; tests
see only the AcsDevice surface.

The connection to the ACS is two-tracked: vitro's ``open_console``
opens an SSH session to the ACS container on its mgmt IP (used by
host-firewall / pcap / scp helpers in Phase 2 Task 13), while the
TR-069 NBI client talks HTTP straight to ``nbi_url`` from the orchestrator
host — no SSH hop needed.
"""

from __future__ import annotations

import logging
from argparse import Namespace

from typing import Any, ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect

from ._connect import close_console, open_console
from .impls.genieacs import (
    GenieacsTr069Server,
    HostPacketFilter,
    ScpFileTransfer,
    TcpdumpCapture,
)

logger = logging.getLogger(__name__)


class GenieacsAcsCliRoute:
    """CLI/API transport route for GenieACS.

    Holds the route-scoped capability impls. Attributes typed ``Any`` so
    both runtime impls and stub instances satisfy the slot; structural
    isinstance against the device protocol is what verifies the shape
    at registration time.
    """

    tr069_server: Any
    packet_filter: Any
    pcap: Any
    file_transfer: Any


class GenieacsAcs(VitroDevice):
    """GenieACS driver — TR-069 NBI in front of MongoDB-backed inventory."""

    device_type = "linux_acs"
    routes: ClassVar[tuple[str, ...]] = ("cli",)
    default_route: ClassVar[str] = "cli"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._acs_url: str = config.get(
            "nbi_url", f"http://{config.get('ipv4_addr', '127.0.0.1')}:7557"
        )

        self.cli = GenieacsAcsCliRoute()

        # AcsDevice capability namespaces
        self.cli.tr069_server = GenieacsTr069Server(self)
        self.cli.packet_filter = HostPacketFilter(self)
        self.cli.pcap = TcpdumpCapture(self)
        self.cli.file_transfer = ScpFileTransfer(self)

        # Default-route aliasing — explicit against the typed route holder
        # (self.cli), NOT getattr(self, self.default_route) which the checker
        # sees as Any. See architecture-overview.md §8.
        self.tr069_server = self.cli.tr069_server
        self.packet_filter = self.cli.packet_filter
        self.pcap = self.cli.pcap
        self.file_transfer = self.cli.file_transfer

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Open an SSH console to the ACS host (mgmt bridge).

        The console is used by Phase 2 Task 13 capabilities
        (HostPacketFilter / TcpdumpCapture / ScpFileTransfer) — the
        TR-069 NBI itself is reached over HTTP and needs no console.
        """
        self._console = open_console(
            self._config, self._cmdline_args, name=self.device_name
        )
        logger.info(
            "%s booted (mgmt console open, NBI at %s)", self.device_name, self._acs_url
        )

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
