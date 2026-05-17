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

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect
from testprotocols.models.impairment import ImpairmentProfile

from . import _linux_iface as _iface
from ._connect import close_console, open_console

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Transient event profiles
# ---------------------------------------------------------------------------

_VALID_EVENTS = frozenset({"blackout", "brownout", "latency_spike", "packet_storm"})


def _build_transient_profile(
    event: str,
    previous: ImpairmentProfile,
    **kwargs: float | int,
) -> ImpairmentProfile:
    """Construct an ImpairmentProfile for a named transient event.

    *previous* is used as the baseline; only the fields relevant to the event
    type are overridden.

    Supported events:

    ``"blackout"``
        100 % packet loss; preserves baseline latency/jitter.
    ``"brownout"``
        Degraded link.  Kwargs: ``latency_ms`` (default 200),
        ``jitter_ms`` (default *previous.jitter_ms*),
        ``loss_percent`` (default 30.0).
    ``"latency_spike"``
        Temporary high latency.  Kwargs: ``spike_latency_ms`` (default 500),
        ``jitter_ms`` (default 100).
    ``"packet_storm"``
        Burst of packet loss.  Kwargs: ``loss_percent`` (default 50.0),
        ``latency_ms`` (default 100), ``jitter_ms`` (default 80).
    """
    if event == "blackout":
        return ImpairmentProfile(
            latency_ms=previous.latency_ms,
            jitter_ms=previous.jitter_ms,
            loss_percent=100.0,
            bandwidth_limit_mbps=None,
        )
    if event == "brownout":
        return ImpairmentProfile(
            latency_ms=int(kwargs.get("latency_ms", 200)),
            jitter_ms=int(kwargs.get("jitter_ms", previous.jitter_ms)),
            loss_percent=float(kwargs.get("loss_percent", 30.0)),
            bandwidth_limit_mbps=previous.bandwidth_limit_mbps,
        )
    if event == "latency_spike":
        return ImpairmentProfile(
            latency_ms=int(kwargs.get("spike_latency_ms", 500)),
            jitter_ms=int(kwargs.get("jitter_ms", 100)),
            loss_percent=previous.loss_percent,
            bandwidth_limit_mbps=previous.bandwidth_limit_mbps,
        )
    if event == "packet_storm":
        return ImpairmentProfile(
            latency_ms=int(kwargs.get("latency_ms", 100)),
            jitter_ms=int(kwargs.get("jitter_ms", 80)),
            loss_percent=float(kwargs.get("loss_percent", 50.0)),
            bandwidth_limit_mbps=previous.bandwidth_limit_mbps,
        )
    raise ValueError(
        f"Unknown transient event: {event!r}. "
        f"Expected one of: {', '.join(sorted(_VALID_EVENTS))}."
    )


def _profile_from_dict(data: dict) -> ImpairmentProfile:
    """Convert a dict to ImpairmentProfile."""
    return ImpairmentProfile(
        latency_ms=data.get("latency_ms", 0),
        jitter_ms=data.get("jitter_ms", 0),
        loss_percent=data.get("loss_percent", 0),
        bandwidth_limit_mbps=data.get("bandwidth_limit_mbps"),
    )


def _build_tc_cmd(interface: str, profile: ImpairmentProfile) -> str:
    """Build a tc netem command string from an ImpairmentProfile."""
    cmd = f"tc qdisc replace dev {interface} root netem"
    cmd += f" delay {profile.latency_ms}ms"
    if profile.jitter_ms > 0:
        cmd += f" {profile.jitter_ms}ms"
    if profile.loss_percent > 0:
        cmd += f" loss {profile.loss_percent}%"
    if profile.bandwidth_limit_mbps is not None:
        cmd += f" rate {profile.bandwidth_limit_mbps}mbit"
    return cmd


class LinuxTrafficController(VitroDevice):
    """Traffic controller using tc netem on a Linux container.

    Config expects:
        Managed interfaces are read from the environment config's
        ``tc_interfaces`` section (e.g. {"eth-north": {...}, "eth-dut": {...}}).
    """

    device_type = "linux_traffic_controller"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._interfaces: list[str] = []
        # Background thread cancel event for inject_transient auto-restore
        self._restore_cancel: threading.Event | None = None
        self.netem = self._NetemImpl(self)
        # TrafficControllerDevice archetype additionally requires
        # ip_interface. Wrapped over the testbed-local _linux_iface helpers.
        self.ip_interface = self._IpInterfaceImpl(self)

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

    class _NetemImpl:
        """Concrete NetemController template compiled against LinuxTrafficController."""

        def __init__(self, device: "LinuxTrafficController") -> None:
            self._device = device

        def set_impairment_profile(self, profile: ImpairmentProfile | dict) -> None:
            """Apply impairment to all managed interfaces.

            Cancels any pending auto-restore from :meth:`inject_transient`.
            """
            device = self._device
            device._cancel_restore()
            if isinstance(profile, dict):
                profile = _profile_from_dict(profile)
            for iface in device._interfaces:
                cmd = _build_tc_cmd(iface, profile)
                device.execute_command(cmd)
            logger.info(
                "%s: applied impairment profile to all interfaces: %s",
                device.device_name,
                profile,
            )

        def set_interface_profile(
            self, interface: str, profile: ImpairmentProfile | dict
        ) -> None:
            """Apply impairment to a specific interface.

            Cancels any pending auto-restore from :meth:`inject_transient`.

            :raises ValueError: if *interface* is not in the configured set.
            """
            device = self._device
            device._validate_interface(interface)
            device._cancel_restore()
            if isinstance(profile, dict):
                profile = _profile_from_dict(profile)
            cmd = _build_tc_cmd(interface, profile)
            device.execute_command(cmd)
            logger.info(
                "%s: applied impairment on %s: %s",
                device.device_name,
                interface,
                profile,
            )

        def get_interface_profile(self, interface: str) -> ImpairmentProfile:
            """Read current tc netem settings from an interface.

            :raises ValueError: if *interface* is not in the configured set.
            """
            device = self._device
            device._validate_interface(interface)
            output = device.execute_command(f"tc qdisc show dev {interface}")
            # Parse basic netem params from output
            latency = jitter = loss = 0.0
            bw = None

            m = re.search(r"delay\s+([\d.]+)ms(?:\s+([\d.]+)ms)?", output)
            if m:
                latency = float(m.group(1))
                if m.group(2):
                    jitter = float(m.group(2))
            m = re.search(r"loss\s+([\d.]+)%", output)
            if m:
                loss = float(m.group(1))
            m = re.search(r"rate\s+([\d.]+)([KMG]?)bit", output)
            if m:
                rate = float(m.group(1))
                unit = m.group(2)
                if unit == "K":
                    rate /= 1000
                elif unit == "G":
                    rate *= 1000
                bw = rate
            return ImpairmentProfile(
                latency_ms=int(latency),
                jitter_ms=int(jitter),
                loss_percent=loss,
                bandwidth_limit_mbps=int(bw) if bw is not None else None,
            )

        def get_interface_profiles(self) -> dict[str, ImpairmentProfile]:
            """Read profiles from all managed interfaces."""
            return {
                iface: self.get_interface_profile(iface)
                for iface in self._device._interfaces
            }

        def clear(self) -> None:
            """Remove all impairment from all managed interfaces.

            Cancels any pending auto-restore from :meth:`inject_transient`.
            """
            device = self._device
            device._cancel_restore()
            for iface in device._interfaces:
                # Only attempt to delete the root qdisc if a netem is actually
                # attached. The default kernel qdisc would otherwise produce
                # an ENOENT on every boot ("Cannot delete qdisc with handle
                # of zero") that scrolls past in DEBUG logs.
                show = device.execute_command(f"tc qdisc show dev {iface} root")
                if "netem" in show:
                    device.execute_command(f"tc qdisc del dev {iface} root")
            logger.info("%s: cleared all impairment", device.device_name)

        def inject_transient(
            self, event: str, duration_ms: int, **kwargs: float | int
        ) -> None:
            """Inject a transient impairment event; returns immediately.

            Reads current per-interface kernel state, applies the transient
            profile to all interfaces, then starts a daemon thread that
            restores each interface to its pre-injection profile after
            *duration_ms*.

            A concurrent call to ``set_impairment_profile``,
            ``set_interface_profile``, ``clear``, or another
            ``inject_transient`` cancels the pending restore before
            proceeding.

            :param event: ``"blackout"``, ``"brownout"``, ``"latency_spike"``,
                or ``"packet_storm"``.
            :param duration_ms: Transient duration in milliseconds.
            :param kwargs: Event-specific overrides forwarded to
                :func:`_build_transient_profile`.
            :raises ValueError: if *event* is not a recognised event type.
            """
            device = self._device
            device._cancel_restore()

            # Snapshot current state for ALL interfaces before applying transient
            previous: dict[str, ImpairmentProfile] = self.get_interface_profiles()

            # Build transient using first interface's profile as baseline
            baseline = previous[device._interfaces[0]]
            transient = _build_transient_profile(event, baseline, **kwargs)

            # Apply transient to ALL interfaces
            for iface in device._interfaces:
                cmd = _build_tc_cmd(iface, transient)
                device.execute_command(cmd)

            cancel_event = threading.Event()
            device._restore_cancel = cancel_event

            def _restore() -> None:
                cancelled = cancel_event.wait(timeout=duration_ms / 1000.0)
                if not cancelled:
                    for iface, prof in previous.items():
                        cmd = _build_tc_cmd(iface, prof)
                        device.execute_command(cmd)
                    logger.info(
                        "%s: transient %s (%d ms) restored",
                        device.device_name,
                        event,
                        duration_ms,
                    )

            threading.Thread(
                target=_restore,
                daemon=True,
                name=f"tc-restore-{device.device_name}",
            ).start()
            logger.info(
                "%s: transient %s (%d ms) injected (restore scheduled)",
                device.device_name,
                event,
                duration_ms,
            )

    # ------------------------------------------------------------------
    # IpInterface capability — required by TrafficControllerDevice archetype.
    # Delegates to LinuxDevice's native methods. Three methods not on
    # LinuxDevice (mtu, enable/disable_ipv6) shell out directly.
    # ------------------------------------------------------------------

    class _IpInterfaceImpl:
        """IpInterface capability over LinuxDevice's native methods."""

        def __init__(self, device: "LinuxTrafficController") -> None:
            self._device = device

        def get_interface_ipv4addr(self, interface: str) -> str:
            return self._device.get_interface_ipv4addr(interface)

        def get_interface_ipv6addr(self, interface: str) -> str:
            return self._device.get_interface_ipv6addr(interface)

        def get_interface_link_local_ipv6addr(self, interface: str) -> str:
            return self._device.get_interface_link_local_ipv6addr(interface)

        def get_interface_macaddr(self, interface: str) -> str:
            return self._device.get_interface_macaddr(interface)

        def get_interface_mask(self, interface: str) -> str:
            return self._device.get_interface_mask(interface)

        def get_interface_mtu_size(self, interface: str) -> int:
            output = self._device.execute_command(f"cat /sys/class/net/{interface}/mtu")
            return int(output.strip())

        def is_link_up(
            self,
            interface: str,
            pattern: str = "BROADCAST,MULTICAST,UP",
        ) -> bool:
            return self._device.is_link_up(interface, pattern)

        def set_link_state(self, interface: str, state: str) -> None:
            self._device.set_link_state(interface, state)

        def enable_ipv6(self) -> None:
            self._device.execute_command("sysctl -w net.ipv6.conf.all.disable_ipv6=0")

        def disable_ipv6(self) -> None:
            self._device.execute_command("sysctl -w net.ipv6.conf.all.disable_ipv6=1")

        def set_static_ip(
            self,
            interface: str,
            ip_address: IPv4Address,
            netmask: IPv4Address,
        ) -> None:
            self._device.set_static_ip(interface, ip_address, netmask)

        def remove_static_ip(self, interface: str) -> None:
            self._device.remove_static_ip(interface)
