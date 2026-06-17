"""pjsua-based SIP phone device driver.

Adapted from boardfarm3/devices/pjsip_phone.py. Implements the
testprotocols.SipPhone contract (v0.2.0 — 40 abstract methods including
MWI, presence, and offline-message observers) using a pjsua CLI running
inside a Linux container reachable via local_cmd (docker exec).

pjsua runs in the *foreground* of the pexpect console so that call
control keystrokes (m, a, h, q, H, v, ], u) are delivered directly to
pjsua's interactive prompt.  The device pexpect console therefore stays
inside pjsua's interactive session (prompt ``>>>``) from
``phone_start()`` until ``phone_kill()``.

The device exposes ``.number`` (phone number) and ``.phone_started``
(bool lifecycle flag) as top-level attributes. ``device_name`` is
inherited from ``VitroDevice`` and used by step definitions for
log / assertion messages.
"""

from __future__ import annotations

import logging
from argparse import Namespace
from typing import ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect
from testprotocols import DhcpClient, IpInterface, SipPhone

from . import _linux_iface as _iface
from ._connect import close_console, open_console
from .impls.pjsua_sip import PjsuaSipPhoneImpl
from .impls.linux_net import LinuxIpInterfaceImpl, LinuxDhcpClientImpl

logger = logging.getLogger(__name__)


class PjsuaCliRoute:
    """CLI transport route for the PjsuaPhone."""

    sip_phone: SipPhone
    ip_interface: IpInterface
    dhcp_client: DhcpClient


class PjsuaPhone(VitroDevice):
    """pjsua SIP phone device driver."""

    device_type = "linux_sip_phone"
    routes: ClassVar[tuple[str, ...]] = ("cli",)
    default_route: ClassVar[str] = "cli"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self.number: str = config.get("number", "")
        self.sipserver_registrar_host: str | None = config.get(
            "sipserver_registrar_host"
        )
        self.phone_started: bool = False
        # Set in phone_config(); initial value is the legacy default.
        self._sipserver_fqdn: str = "sipcenter.boardfarm.com"
        # SipPhoneDevice.aors — populated in phone_config() once the server
        # FQDN is known. Single-line phone; multi-line testbeds would append.
        self.aors: list[str] = []

        self.cli = PjsuaCliRoute()
        self.cli.sip_phone = PjsuaSipPhoneImpl(self)
        self.cli.ip_interface = LinuxIpInterfaceImpl(self)
        self.cli.dhcp_client = LinuxDhcpClientImpl(self)

        # Default-route aliasing — explicit against the typed route holder
        # (self.cli), NOT getattr(self, self.default_route) which the checker
        # sees as Any. See architecture-overview.md §8.
        self.sip_phone = self.cli.sip_phone
        self.ip_interface = self.cli.ip_interface
        self.dhcp_client = self.cli.dhcp_client

    # Lifecycle
    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        logger.info("%s booted", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        # Configuration (phone_config) happens in the Background step once the
        # SIP server address is known. Nothing to do here.
        logger.info(
            "%s configure (noop — real config runs in Background step)",
            self.device_name,
        )

    def close(self) -> None:
        try:
            if self.phone_started:
                self.sip_phone.phone_kill()
        finally:
            close_console(self._console)
            self._console = None

    # ------------------------------------------------------------------
    # Connectivity + interface helpers (called by inner template impls)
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
