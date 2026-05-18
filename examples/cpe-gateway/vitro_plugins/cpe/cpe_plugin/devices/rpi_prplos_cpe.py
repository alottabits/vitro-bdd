"""Driver for the Raspberry Pi 4 running prplOS.

Structurally satisfies ``testprotocols.devices.cpe.CpeDevice``. Drives
the CPE over its serial console via picocom (``connection_type:
local_cmd`` + ``picocom -b 115200 /dev/ttyUSB0``).

Per the console-only scope addendum (2026-05-18) there is no routes
mechanism: ``cpe.firewall`` is the ``UciFirewall`` directly, no
``cpe.uci.firewall`` indirection. Capabilities not exercised by any UC
in this scope (the Wi-Fi family, ip_*, nat, conntrack, ntp_client,
hw_console, device_management, device_lifecycle, tr069_client) are
attached as ``_NotImplementedStub`` instances — runtime-checkable
Protocols only check attribute *presence*, so this is enough for
``isinstance(driver, CpeDevice)`` to hold.

Boot orchestration (Tasks 16–20 fill in the bodies):

* ``vitro_device_boot`` — open console; look up ACS via device_manager;
  if the CPE isn't yet registered with the ACS, issue a console
  ``reboot`` and wait for the Boot Inform. This mirrors boardfarm's
  ``RPiPrplOSCPE.boardfarm_device_boot`` pattern (see
  ``boardfarm3/devices/rpiprplos_cpe.py`` lines 1167–1232) but without
  the full provisioning / management-server-configure dance — our
  prplOS image already has CWMP configured to point at our ACS.
* ``vitro_skip_boot`` — open console only, no reboot, no ACS dance.
  For when the testbed was brought up earlier and the user just wants
  to run tests against current state. Matches boardfarm's
  ``boardfarm_skip_boot`` (same file, line 1292).
"""

from __future__ import annotations

import logging
import time
from argparse import Namespace
from typing import ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.exceptions import DeviceNotFoundError
from vitro.libraries.vitro_pexpect import VitroPexpect

from . import _linux_iface as _iface
from ._connect import close_console, open_console
from .impls.uci import UciFirewall, UciFirewallZones

logger = logging.getLogger(__name__)

# Time budget for the CPE to register with the ACS after a reboot.
# Composed of: (a) CPE shutdown + boot to userspace (~30s typical),
# (b) network up + DHCP lease on WAN (~5-15s), (c) iCWMPD init + first
# Inform (~10-20s). The 240s ceiling matches a defensible production
# SLO and gives slack for a slow boot.
_ACS_REG_TIMEOUT_S: int = 240
_ACS_REG_POLL_S: int = 5


class _NotImplementedStub:
    """Attribute-presence stub for CpeDevice capabilities out of v1 scope.

    isinstance(self, <Protocol>) succeeds because runtime_checkable
    Protocols only verify attribute presence; calls raise
    NotImplementedError naming the missing capability so debugging
    is unambiguous.
    """

    def __init__(self, capability_name: str) -> None:
        self._capability_name = capability_name

    def __getattr__(self, item: str):
        if item.startswith("_"):
            raise AttributeError(item)
        raise NotImplementedError(
            f"{self._capability_name}.{item} not implemented in cpe-gateway example "
            f"(console-only scope; see plan addendum 2026-05-18)"
        )


class RpiPrplosCpe(VitroDevice):
    """RPi 4 prplOS CPE driver (serial console + UCI)."""

    device_type: ClassVar[str] = "linux_cpe"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._cwmp_id: str = config["cwmp_device_id"]
        self._wan_iface: str = config.get("wan_iface", "eth1")
        self._lan_iface: str = config.get("lan_iface", "br-lan")

        # Real capabilities driven by UCs.
        self.firewall = UciFirewall(self)
        self.firewall_zones = UciFirewallZones(self)

        # CpeDevice archetype stubs (out of v1 scope).
        self.tr069_client       = _NotImplementedStub("tr069_client")
        self.device_management  = _NotImplementedStub("device_management")
        self.device_lifecycle   = _NotImplementedStub("device_lifecycle")
        self.hw_console         = _NotImplementedStub("hw_console")
        self.wifi_radio         = _NotImplementedStub("wifi_radio")
        self.wifi_bss           = _NotImplementedStub("wifi_bss")
        self.wifi_stations      = _NotImplementedStub("wifi_stations")
        self.wifi_rf            = _NotImplementedStub("wifi_rf")
        self.wifi_transitions   = _NotImplementedStub("wifi_transitions")
        self.wifi_onboarding    = _NotImplementedStub("wifi_onboarding")
        self.ip_interface       = _NotImplementedStub("ip_interface")
        self.ip_routing         = _NotImplementedStub("ip_routing")
        self.nat                = _NotImplementedStub("nat")
        self.conntrack          = _NotImplementedStub("conntrack")
        self.ntp_client         = _NotImplementedStub("ntp_client")

    # ------------------------------------------------------------------
    # Lifecycle hooks
    # ------------------------------------------------------------------

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Full boot: open console, then make sure the CPE is registered
        with the ACS, rebooting via the console if not.

        Degrades gracefully if no ACS is in the inventory — the test
        runner can still drive the CPE via UCI; scenarios that need
        ACS-side state will fail with their own DeviceNotFoundError.
        """
        self._console = open_console(
            self._config, self._cmdline_args, name=self.device_name
        )
        logger.info("%s booted (console open via picocom)", self.device_name)

        # Look up the ACS — None if the inventory has no `linux_acs` entry
        # (we're in the optional / live-demo configuration, not full e2e).
        try:
            # Local import to avoid circular plugin-load issues during
            # plugin discovery time.
            from testprotocols.devices.infra import AcsDevice
            acs = device_manager.get_device_by_type(AcsDevice)
        except DeviceNotFoundError:
            logger.warning(
                "%s: no ACS in inventory; skipping ACS-registration check. "
                "Scenarios needing ACS state will fail explicitly.",
                self.device_name,
            )
            return

        self._wait_for_acs_registration(acs)

    @hookimpl(tryfirst=True)
    def vitro_skip_boot(self, config, cmdline_args, device_manager) -> None:
        """Skip-boot path: open console only, no reboot.

        Mirrors boardfarm's RPiPrplOSCPE.boardfarm_skip_boot — used when
        the testbed was already brought up and the user just wants to
        run tests against current state.
        """
        self._console = open_console(
            self._config, self._cmdline_args, name=self.device_name
        )
        logger.info("%s skip-boot (console open; no reboot/registration check)", self.device_name)

    def _wait_for_acs_registration(self, acs) -> None:
        """Poll the ACS for our cwmp_device_id; reboot via console if missing.

        Strategy:
        1. Ask the ACS for its CPE list. If we're in it → done.
        2. If not, issue `reboot` via the picocom console. The serial
           console survives the RPi reboot (USB adapter doesn't go away;
           TX/RX just go silent during boot).
        3. Poll the ACS every _ACS_REG_POLL_S seconds. Give up after
           _ACS_REG_TIMEOUT_S and raise TimeoutError so the session
           fails loudly rather than running scenarios against an
           unreachable CPE.
        """
        cid = self._cwmp_id
        if cid in acs.tr069_server.list_cpes():
            logger.info("%s: already registered with ACS as %s", self.device_name, cid)
            return

        logger.warning(
            "%s: not yet registered with ACS (cwmp_id=%s); issuing reboot via console",
            self.device_name,
            cid,
        )
        self._console.execute_command("reboot")

        deadline = time.monotonic() + _ACS_REG_TIMEOUT_S
        while time.monotonic() < deadline:
            time.sleep(_ACS_REG_POLL_S)
            if cid in acs.tr069_server.list_cpes():
                logger.info(
                    "%s: registered with ACS as %s (took ~%.0fs after reboot)",
                    self.device_name,
                    cid,
                    _ACS_REG_TIMEOUT_S - (deadline - time.monotonic()),
                )
                return
        raise TimeoutError(
            f"{self.device_name}: CPE did not register with the ACS "
            f"as {cid!r} within {_ACS_REG_TIMEOUT_S}s after a reboot"
        )

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        logger.info("%s configure (noop)", self.device_name)

    def close(self) -> None:
        close_console(self._console)
        self._console = None

    # ------------------------------------------------------------------
    # Console helpers (used by UciFirewall / Task 16–19 impls)
    # ------------------------------------------------------------------

    def execute_command(self, cmd: str, timeout: int = -1) -> str:
        if self._console is None:
            raise RuntimeError(f"{self.device_name}: not connected")
        return self._console.execute_command(cmd, timeout=timeout)

    def get_interactive_consoles(self) -> dict[str, VitroPexpect]:
        return {"console": self._console} if self._console else {}

    # Standard Linux interface helpers, delegated to the substrate module
    # (same pattern as examples/sip-telephony's PjsuaPhone).
    def get_interface_ipv4addr(self, interface: str) -> str:
        return _iface.iface_ipv4(self._require_console(), interface)

    def get_interface_ipv6addr(self, interface: str) -> str:
        return _iface.iface_ipv6(self._require_console(), interface)

    def get_interface_macaddr(self, interface: str) -> str:
        return _iface.iface_mac(self._require_console(), interface)

    def is_link_up(self, interface: str, pattern: str = "BROADCAST,MULTICAST,UP") -> bool:
        return _iface.is_link_up(self._require_console(), interface, pattern)

    def _require_console(self) -> VitroPexpect:
        if self._console is None:
            raise RuntimeError(f"{self.device_name}: not connected")
        return self._console
