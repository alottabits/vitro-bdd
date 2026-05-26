"""Linux Traffic Controller Netem capability implementation."""

from __future__ import annotations

import logging
import re
import threading

from testprotocols.models.impairment import ImpairmentProfile

logger = logging.getLogger(__name__)

_VALID_EVENTS = frozenset({"blackout", "brownout", "latency_spike", "packet_storm"})


def _build_transient_profile(
    event: str,
    previous: ImpairmentProfile,
    **kwargs: float | int,
) -> ImpairmentProfile:
    """Construct an ImpairmentProfile for a named transient event."""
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


class LinuxNetemImpl:
    """Concrete NetemController template compiled against LinuxTrafficController."""

    def __init__(self, device) -> None:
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
