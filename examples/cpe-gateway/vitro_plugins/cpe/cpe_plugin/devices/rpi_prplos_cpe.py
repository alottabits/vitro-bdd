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
from datetime import datetime, timezone
from typing import Any, ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.exceptions import DeviceNotFoundError
from vitro.libraries.vitro_pexpect import VitroPexpect

from ._connect import close_console, open_console
from .impls.cpe_tr069 import IcwmpdTr069Client
from .impls.endpoints import IpInterfaceEndpoint
from .impls.linux_net import LinuxIpInterfaceImpl
from .impls.network_probe import NcNetworkProbeImpl
from .impls.uci import UciFirewall, UciFirewallZones

logger = logging.getLogger(__name__)

# Minimum wait after a reboot before we even start polling — gives the
# CPE time to actually start shutting down. We don't need it to be the
# full boot cycle (~60-90s) because the real freshness check is the
# _lastBoot comparison against the pre-reboot baseline; the settle is
# just an optimisation to skip useless early polls.
_REBOOT_SETTLE_S: int = 15

# Total budget for the CPE to send its post-reboot Boot Inform. Composed
# of: (a) CPE shutdown + boot to userspace (~30-60s for prplOS), (b)
# network up + DHCP lease on WAN (~5-15s), (c) iCWMPD init + first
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


class RpiPrplosCpeCliRoute:
    """CLI transport route for RpiPrplosCpe.

    Holds the route-scoped capability impls. Attributes typed as ``Any``
    so both runtime impls and ``_NotImplementedStub`` instances satisfy
    the slot; structural isinstance against the device protocol is what
    verifies the shape at registration time.
    """

    firewall: Any
    firewall_zones: Any
    tr069_client: Any
    ip_interface: Any
    network_probe: Any
    wan_endpoint: Any
    lan_endpoint: Any
    device_management: Any
    device_lifecycle: Any
    hw_console: Any
    wifi_radio: Any
    wifi_bss: Any
    wifi_stations: Any
    wifi_rf: Any
    wifi_transitions: Any
    wifi_onboarding: Any
    ip_routing: Any
    nat: Any
    conntrack: Any
    ntp_client: Any


class RpiPrplosCpe(VitroDevice):
    """RPi 4 prplOS CPE driver (serial console + UCI)."""

    device_type: ClassVar[str] = "linux_cpe"
    routes: ClassVar[tuple[str, ...]] = ("cli",)
    default_route: ClassVar[str] = "cli"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._wan_iface: str = config.get("wan_iface", "eth1")
        self._lan_iface: str = config.get("lan_iface", "br-lan")

        self.cli = RpiPrplosCpeCliRoute()

        # Real capabilities driven by UCs / live demos.
        self.cli.firewall = UciFirewall(self)
        self.cli.firewall_zones = UciFirewallZones(self)
        self.cli.tr069_client = IcwmpdTr069Client(self)
        self.cli.ip_interface = LinuxIpInterfaceImpl(self)
        self.cli.network_probe = NcNetworkProbeImpl(self)
        # NetworkEndpoints are backed by live IpInterface lookups so a
        # WAN address learned via DHCP after boot is always current.
        self.cli.wan_endpoint = IpInterfaceEndpoint(self, self._wan_iface)
        self.cli.lan_endpoint = IpInterfaceEndpoint(self, self._lan_iface)

        # Root aliases
        self.firewall = self.cli.firewall
        self.firewall_zones = self.cli.firewall_zones
        self.tr069_client = self.cli.tr069_client
        self.ip_interface = self.cli.ip_interface

        # CpeDevice archetype stubs (out of v1 scope).
        self.cli.device_management = _NotImplementedStub("device_management")
        self.cli.device_lifecycle = _NotImplementedStub("device_lifecycle")
        self.cli.hw_console = _NotImplementedStub("hw_console")
        self.cli.wifi_radio = _NotImplementedStub("wifi_radio")
        self.cli.wifi_bss = _NotImplementedStub("wifi_bss")
        self.cli.wifi_stations = _NotImplementedStub("wifi_stations")
        self.cli.wifi_rf = _NotImplementedStub("wifi_rf")
        self.cli.wifi_transitions = _NotImplementedStub("wifi_transitions")
        self.cli.wifi_onboarding = _NotImplementedStub("wifi_onboarding")
        self.cli.ip_routing = _NotImplementedStub("ip_routing")
        self.cli.nat = _NotImplementedStub("nat")
        self.cli.conntrack = _NotImplementedStub("conntrack")
        self.cli.ntp_client = _NotImplementedStub("ntp_client")

        # Default-route aliasing — single source of truth: default_route
        default = getattr(self, self.default_route)
        self.firewall = default.firewall
        self.firewall_zones = default.firewall_zones
        self.tr069_client = default.tr069_client
        self.ip_interface = default.ip_interface
        self.device_management = default.device_management
        self.device_lifecycle = default.device_lifecycle
        self.hw_console = default.hw_console
        self.wifi_radio = default.wifi_radio
        self.wifi_bss = default.wifi_bss
        self.wifi_stations = default.wifi_stations
        self.wifi_rf = default.wifi_rf
        self.wifi_transitions = default.wifi_transitions
        self.wifi_onboarding = default.wifi_onboarding
        self.ip_routing = default.ip_routing
        self.nat = default.nat
        self.conntrack = default.conntrack
        self.ntp_client = default.ntp_client
        self.network_probe = default.network_probe
        self.wan_endpoint = default.wan_endpoint
        self.lan_endpoint = default.lan_endpoint

    # ------------------------------------------------------------------
    # Lifecycle hooks
    # ------------------------------------------------------------------

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Full boot: open console, ALWAYS issue a reboot via the console,
        then wait for the CPE to come back online (and re-register with
        the ACS if one is present).

        Matches boardfarm's RPiPrplOSCPE.boardfarm_device_boot semantic
        (see boardfarm3/devices/rpiprplos_cpe.py:1167) — full boot
        guarantees a clean post-reboot state. Use ``--skip-boot`` to
        bypass when you just want to attach to the running testbed.

        Degrades gracefully if no ACS is in the inventory: still reboots
        the CPE; just doesn't poll list_cpes for re-registration
        confirmation. The CPE will still come up to a clean state on
        its own DHCP/CWMP timers.
        """
        self._console = open_console(
            self._config, self._cmdline_args, name=self.device_name
        )
        logger.info("%s booted (console open via picocom)", self.device_name)

        # Cache the CPE id BEFORE the reboot — the console may not be
        # responsive immediately after the reboot is issued, and we need
        # the id for the post-reboot re-registration poll.
        cpe_id = self.tr069_client.get_id()
        logger.info("%s: CPE id from CWMP config = %s", self.device_name, cpe_id)

        # Look up the ACS — may be absent (live-demo / minimal config).
        try:
            from testprotocols.devices.infra import AcsDevice

            acs = device_manager.get_device_by_type(AcsDevice)
        except DeviceNotFoundError:
            acs = None

        logger.warning(
            "%s: full-boot mode — issuing reboot to ensure clean post-reboot state",
            self.device_name,
        )
        # Capture the wall-clock moment we issued the reboot. Any later
        # check that wants to confirm the reboot happened compares this
        # timestamp against an ACS-side post-reboot signal (last_boot_time,
        # see _wait_for_post_reboot_inform). Using a local timestamp
        # instead of a pre-reboot ACS read avoids: (a) an extra round-trip,
        # (b) a fallback path for "what if the ACS had no prior record",
        # (c) any assumption that we *can* query the ACS before reboot.
        reboot_issued_at = datetime.now(timezone.utc)
        self._console.execute_command("reboot")

        if acs is None:
            logger.warning(
                "%s: no ACS in inventory; sleeping %ds to let the reboot complete, "
                "then returning. Scenarios that need ACS state will fail explicitly.",
                self.device_name,
                _REBOOT_SETTLE_S + 60,
            )
            time.sleep(_REBOOT_SETTLE_S + 60)
            return

        self._wait_for_post_reboot_inform(acs, cpe_id, reboot_issued_at)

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
        logger.info(
            "%s skip-boot (console open; no reboot/registration check)",
            self.device_name,
        )

    def _wait_for_post_reboot_inform(
        self,
        acs,
        cpe_id: str,
        reboot_issued_at: datetime,
    ) -> None:
        """Poll the ACS until a post-reboot Boot Inform from the CPE has landed.

        ``reboot_issued_at`` is the wall-clock moment we sent the
        ``reboot`` command to the CPE. We declare re-registration only
        when ``get_cpe_connection_status(cpe_id).last_boot_time`` is
        later than that timestamp — that's the unambiguous signal that
        a Boot Inform arrived AFTER the reboot we issued, not just the
        stale pre-reboot record the ACS keeps indefinitely.

        Using a local wall-clock baseline (rather than a pre-reboot
        ACS read of ``_lastBoot``) means: no extra ACS round-trip
        before the reboot, no fallback path for "what if the ACS had
        no prior record of this CPE", and the same check works whether
        the CPE has informed the ACS before or not.
        """
        logger.info(
            "%s: rebooted at %s; sleeping %ds before polling ACS",
            self.device_name,
            reboot_issued_at.isoformat(timespec="seconds"),
            _REBOOT_SETTLE_S,
        )
        time.sleep(_REBOOT_SETTLE_S)

        started = time.monotonic()
        deadline = started + _ACS_REG_TIMEOUT_S - _REBOOT_SETTLE_S
        while time.monotonic() < deadline:
            try:
                status = acs.tr069_server.get_cpe_connection_status(cpe_id)
            except Exception as exc:  # noqa: BLE001
                logger.debug(
                    "%s: get_cpe_connection_status raised %s",
                    self.device_name,
                    exc,
                )
                time.sleep(_ACS_REG_POLL_S)
                continue

            if status.last_boot_time and status.last_boot_time > reboot_issued_at:
                logger.info(
                    "%s: re-registered with ACS as %s (~%.0fs post-reboot; "
                    "last_boot_time=%s > reboot_issued_at=%s)",
                    self.device_name,
                    cpe_id,
                    _REBOOT_SETTLE_S + (time.monotonic() - started),
                    status.last_boot_time.isoformat(timespec="seconds"),
                    reboot_issued_at.isoformat(timespec="seconds"),
                )
                self._activate_console_post_reboot()
                return
            time.sleep(_ACS_REG_POLL_S)
        raise TimeoutError(
            f"{self.device_name}: CPE did not send a post-reboot Boot Inform "
            f"to the ACS (no last_boot_time > {reboot_issued_at.isoformat()}) "
            f"within {_ACS_REG_TIMEOUT_S}s"
        )

    def _activate_console_post_reboot(self) -> None:
        """Advance the prplOS console past "Please press Enter to activate".

        After a reboot, iCWMPD comes up early (which is why our Boot
        Inform check passes), but the *shell* on /dev/ttyAMA0 sits at
        a "Please press Enter to activate this console" prompt until
        any input arrives. Without nudging it, the first user command
        through ``cpe.execute_command(...)`` would be silently consumed
        as the "Enter" trigger — its text eaten by the activate prompt
        instead of executed as a shell command. The visible symptom is
        a wave of buffered kernel-boot output streaming out only when
        the user finally calls something, which can look misleadingly
        like a fresh reboot was triggered by that call.

        We send a bare newline (the Enter), drain the buffered
        kernel-boot output by expecting the shell prompt, then re-apply
        the terminal settings (lost across the reboot). Best-effort: a
        failure here doesn't fail bring-up, but logs a warning so the
        next-command-is-eaten symptom is debuggable.
        """
        if self._console is None:
            return
        try:
            self._console.sendline("")  # the "Enter" to activate the console
            # ``_shell_prompt`` is set by concrete VitroPexpect subclasses
            # (LocalCmd / AuthenticatedSsh / etc.) but not declared on the
            # abstract base, so mypy can't see it.
            self._console.expect(self._console._shell_prompt, timeout=15)  # type: ignore[attr-defined]
            self._console.execute_command("stty columns 400; export TERM=xterm")
            logger.info(
                "%s: post-reboot console activated; shell prompt is ready",
                self.device_name,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "%s: post-reboot console activation failed (%s); the next "
                "user command may be consumed by 'Press Enter to activate'",
                self.device_name,
                exc,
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

    def _require_console(self) -> VitroPexpect:
        if self._console is None:
            raise RuntimeError(f"{self.device_name}: not connected")
        return self._console
