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
from argparse import Namespace
from typing import ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect

from . import _linux_iface as _iface
from ._connect import close_console, open_console
from .impls.uci import UciFirewall, UciFirewallZones

logger = logging.getLogger(__name__)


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

        The reboot-on-stale-registration logic (Task 15 reminder in the
        task tracker) is implemented in Phase 3 Task 20; for now the
        boot hook just opens the console so plugin discovery works.
        """
        self._console = open_console(
            self._config, self._cmdline_args, name=self.device_name
        )
        logger.info("%s booted (console open via picocom)", self.device_name)
        # TODO Task 20: look up ACS via device_manager, list_cpes(),
        # reboot via `execute_command("reboot")` if our cwmp_device_id
        # isn't in the list, then wait for the Boot Inform.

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
