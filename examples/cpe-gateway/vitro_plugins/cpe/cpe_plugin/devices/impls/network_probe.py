"""NetworkProbe capability implementation backed by ``nc`` on the device.

Satisfies ``testprotocols.network_probe.NetworkProbe`` for the
Linux-substrate containers and the CPE driver.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any


class NcNetworkProbeImpl:
    """NetworkProbe implementation that shells out to ``nc`` / ``ping`` on the device."""

    def __init__(self, device: Any) -> None:  # noqa: ANN401
        self._device = device

    def _rc_zero(self, cmd: str) -> bool:
        """Run *cmd* and return whether it exited 0.

        The marker ``PROBE_RC=<exit>`` makes the verdict robust against console
        noise — a missing/garbled marker is treated as failure (unreachable).
        """
        output = self._device.execute_command(f"({cmd}; echo PROBE_RC=$?)")
        for token in output.split():
            if token.startswith("PROBE_RC="):
                try:
                    return int(token.split("=", 1)[1]) == 0
                except ValueError:
                    return False
        return False

    def tcp_can_connect(self, host: str, port: int, timeout: int = 5) -> bool:
        """Attempt a TCP connection to *host*:*port*.

        Runs ``nc -z -w <timeout> <host> <port>`` and returns ``True`` iff
        the three-way handshake completes within the deadline.
        """
        return self._rc_zero(f"nc -z -w {timeout} {host} {port}")

    def icmp_can_reach(self, host: str, count: int = 1, timeout: int = 5) -> bool:
        """Attempt an ICMP echo to *host*.

        Runs ``ping -c <count> -W <timeout> <host>`` and returns ``True`` iff at
        least one echo reply returns within the deadline (read-only).
        """
        return self._rc_zero(f"ping -c {count} -W {timeout} {host}")

    def udp_can_reach(self, host: str, port: int, timeout: int = 5) -> bool:
        """Attempt a UDP exchange with *host*:*port*.

        Runs ``nc -u -z -w <timeout> <host> <port>``. UDP is connectionless, so a
        definitive verdict depends on a responder at the target replying within
        the deadline; without one this reflects only that the datagram was sent.
        """
        return self._rc_zero(f"nc -u -z -w {timeout} {host} {port}")
