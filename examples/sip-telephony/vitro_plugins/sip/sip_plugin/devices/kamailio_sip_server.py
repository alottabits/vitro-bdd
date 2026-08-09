"""Kamailio + RTPEngine SIP server device driver.

Adapted from boardfarm3.devices.kamailio. Implements
testprotocols.SipServer over a local_cmd (docker exec) connection to
the ``sipcenter`` container from the SIP testbed compose file.

This driver rides on sipcenter v1.3.0's capabilities:

* ``init.sh`` in the image owns all start-up sequencing (Kamailio start,
  RTPEngine start, rsyslog piping of kamailio logs into
  ``/var/log/kamailio/kamailio.log``).  The driver does not second-guess
  it — ``vitro_device_boot`` only waits for ``kamcmd core.uptime`` to
  become responsive.
* The dialog module is loaded, so ``kamcmd dlg.stats_active`` is the
  authoritative source of active-call counts.
* ``rtpengine-ctl`` is on PATH, so RTPEngine stats come from
  ``rtpengine-ctl list numsessions``.
* Kamailio's JSONRPC HTTP interface is exposed on port 8080, used for
  MWI / presence publish + subscribe calls (``pua.publish``,
  ``pua.subscribe``).

The voicemail sidecar container (``voicemail``) is reached via
``subprocess.run(["docker", "exec", "voicemail", ...])`` from the
orchestrator host, since the driver's own connection targets
``sipcenter`` and not ``voicemail``.
"""

from __future__ import annotations

import logging
import time
from argparse import Namespace
from typing import ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect
from testprotocols import FileTransfer, PcapCapture, SipServer

from . import _linux_iface as _iface
from ._connect import close_console, open_console
from .impls.kamailio_server import KamailioSipServerImpl
from .impls.linux_net import LinuxPcapCaptureImpl, LinuxFileTransferImpl

logger = logging.getLogger(__name__)


class KamailioCliRoute:
    """CLI transport route for Kamailio."""

    sip_server: SipServer
    pcap: PcapCapture
    file_transfer: FileTransfer


class KamailioSipServer(VitroDevice):
    """Kamailio SIP server device driver."""

    routes: ClassVar[tuple[str, ...]] = ("cli",)
    default_route: ClassVar[str] = "cli"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._ipv4 = config.get("ipv4_addr")
        self._ipv6 = config.get("ipv6_addr")

        self.cli = KamailioCliRoute()
        # SipServer.aor_domain (testprotocols 0.8) — the host part callers
        # embed in AORs targeting this server — lives on the capability impl.
        # Defaults to the bare hostname served by this testbed's sip-dns
        # (``sipcenter``); override per-deployment via the inventory
        # ``aor_domain`` config key.
        self.cli.sip_server = KamailioSipServerImpl(
            self, aor_domain=config.get("aor_domain", "sipcenter")
        )
        self.cli.pcap = LinuxPcapCaptureImpl(self)
        self.cli.file_transfer = LinuxFileTransferImpl(self)

        # Default-route aliasing — explicit against the typed route holder
        # (self.cli), NOT getattr(self, self.default_route) which the checker
        # sees as Any. See architecture-overview.md §8.
        self.sip_server = self.cli.sip_server
        self.pcap = self.cli.pcap
        self.file_transfer = self.cli.file_transfer

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Boot hook: connect and wait for Kamailio to become responsive.

        The sipcenter v1.3.0 image's ``init.sh`` handles all start-up
        sequencing (Kamailio, RTPEngine, rsyslog).  The driver just polls
        ``kamcmd core.uptime`` until it returns — bounded 60s.
        """
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            out = self.execute_command("kamcmd core.uptime 2>&1 || true")
            if "uptime" in out:
                logger.info("%s booted (Kamailio responsive)", self.device_name)
                return
            time.sleep(2)
        raise RuntimeError("sipcenter kamailio did not become responsive within 60s")

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        logger.info("%s configure (noop)", self.device_name)

    def close(self) -> None:
        close_console(self._console)
        self._console = None

    # ------------------------------------------------------------------
    # Connectivity + helpers (called by inner template impls)
    # ------------------------------------------------------------------

    def execute_command(self, cmd: str, timeout: int = -1) -> str:
        if self._console is None:
            msg = f"{self.device_name}: not connected"
            raise RuntimeError(msg)
        return self._console.execute_command(cmd, timeout=timeout)

    def get_interactive_consoles(self) -> dict[str, VitroPexpect]:
        return {"console": self._console} if self._console else {}

    def _require_console(self) -> VitroPexpect:
        if self._console is None:
            msg = f"{self.device_name}: not connected"
            raise RuntimeError(msg)
        return self._console
