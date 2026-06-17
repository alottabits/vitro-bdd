"""Linux traffic controller device implementation.

Ported from boardfarm3.devices.linux_traffic_controller.LinuxTrafficController.
Uses tc netem for WAN impairment injection.

**tc netem principle:**

``tc netem`` operates on egress only.  A Traffic Controller container with two
interfaces connected to opposite sides of a WAN link applies impairment to
traffic as it leaves each interface.

**Transient restore:**

:meth:`_NetemImpl.inject_transient` is fire-and-forget.  A daemon thread
restores each interface to its pre-injection kernel state after
``duration_ms``.  Concurrent calls to ``set_impairment_profile``,
``set_interface_profile``, ``clear``, or a new ``inject_transient`` cancel the
pending restore before proceeding.

Reference: /home/rjvisser/projects/req-tst/boardfarm/boardfarm3/devices/linux_traffic_controller.py
"""

from __future__ import annotations

import logging
import re
import threading
from argparse import Namespace
from ipaddress import IPv4Address
from typing import ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect
from testprotocols.models.impairment import ImpairmentProfile

from . import _linux_iface as _iface
from ._connect import close_console, open_console

from .impls.netem_tc import LinuxNetemImpl
from .impls.linux_net import LinuxIpInterfaceImpl, LinuxPcapCaptureImpl
from .impls.syslog_rsyslog import LinuxSyslogForwardingImpl
from testprotocols import IpInterface, NetemController, PcapCapture
from testprotocols.syslog_config import SyslogConfig

logger = logging.getLogger(__name__)

class LinuxTrafficControllerCliRoute:
    """CLI transport route for LinuxTrafficController."""

    netem: NetemController
    ip_interface: IpInterface
    pcap: PcapCapture
    syslog: SyslogConfig

class LinuxTrafficController(VitroDevice):
    """Traffic controller using tc netem on a Linux container.

    Config expects:
        Managed interfaces are read from the environment config's
        ``tc_interfaces`` section (e.g. {"eth-north": {...}, "eth-dut": {...}}).
    """

    device_type = "linux_traffic_controller"
    routes: ClassVar[tuple[str, ...]] = ("cli",)
    default_route: ClassVar[str] = "cli"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._interfaces: list[str] = []
        # Background thread cancel event for inject_transient auto-restore
        self._restore_cancel: threading.Event | None = None
        
        self.cli = LinuxTrafficControllerCliRoute()
        self.cli.netem = LinuxNetemImpl(self)
        self.cli.ip_interface = LinuxIpInterfaceImpl(self)
        self.cli.pcap = LinuxPcapCaptureImpl(self)
        self.cli.syslog = LinuxSyslogForwardingImpl(self)

        # Default-route aliasing — explicit against the typed route holder
        # (self.cli), NOT getattr(self, self.default_route) which the checker
        # sees as Any. See architecture-overview.md §8.
        self.netem = self.cli.netem
        self.ip_interface = self.cli.ip_interface
        self.pcap = self.cli.pcap
        self.syslog = self.cli.syslog

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Connect and verify tc is available."""
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        self.execute_command("tc -V")
        logger.info("%s booted successfully", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        """Read managed interfaces from environment config and clear existing rules."""
        env_config_raw: object = self.config.get("environment_config", {})
        env_config: dict[str, object] = (
            env_config_raw if isinstance(env_config_raw, dict) else {}
        )
        interfaces_config = env_config.get("interfaces", {})
        if not isinstance(interfaces_config, dict):
            interfaces_config = {}
        self._interfaces = list(interfaces_config.keys())
        if not self._interfaces:
            # Fallback: discover interfaces from the device
            self._interfaces = ["eth-north", "eth-dut"]
            logger.warning(
                "%s: no interfaces in env config, using defaults: %s",
                self.device_name,
                self._interfaces,
            )
        self.netem.clear()
        logger.info(
            "%s configured with interfaces: %s",
            self.device_name,
            self._interfaces,
        )

    def close(self) -> None:
        """Cancel pending restore, clear impairment, and disconnect."""
        self._cancel_restore()
        try:
            self.netem.clear()
        except Exception:  # noqa: BLE001
            pass
        close_console(self._console)
        self._console = None

    # ------------------------------------------------------------------
    # Connectivity + interface helpers (called by inner _IpInterfaceImpl)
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

    def get_interface_ipv4addr(self, interface: str) -> str:
        return _iface.iface_ipv4(self._require_console(), interface)

    def get_interface_ipv6addr(self, interface: str) -> str:
        return _iface.iface_ipv6(self._require_console(), interface)

    def get_interface_link_local_ipv6addr(self, interface: str) -> str:
        return _iface.iface_link_local_ipv6(self._require_console(), interface)

    def get_interface_macaddr(self, interface: str) -> str:
        return _iface.iface_mac(self._require_console(), interface)

    def get_interface_mask(self, interface: str) -> str:
        return _iface.iface_mask(self._require_console(), interface)

    def is_link_up(
        self, interface: str, pattern: str = "BROADCAST,MULTICAST,UP"
    ) -> bool:
        return _iface.is_link_up(self._require_console(), interface, pattern)

    def set_link_state(self, interface: str, state: str) -> None:
        _iface.set_link_state(self._require_console(), interface, state)

    def set_static_ip(self, interface, ip_address, netmask) -> None:
        _iface.set_static_ip(self._require_console(), interface, ip_address, netmask)

    def remove_static_ip(self, interface: str) -> None:
        _iface.remove_static_ip(self._require_console(), interface)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _validate_interface(self, interface: str) -> None:
        """Raise ValueError if *interface* is not in the configured set."""
        if interface not in self._interfaces:
            raise ValueError(
                f"Interface {interface!r} is not configured for "
                f"{self.device_name!r}. Configured interfaces: {self._interfaces}"
            )

    def _cancel_restore(self) -> None:
        """Signal any pending restore thread to abort without restoring."""
        if self._restore_cancel is not None:
            self._restore_cancel.set()
            self._restore_cancel = None

    # ------------------------------------------------------------------
    # NetemController template implementation (inner class)
    # ------------------------------------------------------------------

