"""NetworkProbe capability implementation backed by ``nc`` on the device.

Satisfies ``testprotocols.network_probe.NetworkProbe`` for the
Linux-substrate containers and the CPE driver.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any


class NcNetworkProbeImpl:
    """NetworkProbe implementation that shells out to ``nc -z`` on the device."""

    def __init__(self, device: Any) -> None:  # noqa: ANN401
        self._device = device

    def tcp_can_connect(self, host: str, port: int, timeout: int = 5) -> bool:
        """Attempt a TCP connection to *host*:*port*.

        Runs ``nc -z -w <timeout> <host> <port>`` and returns ``True`` iff
        the three-way handshake completes within the deadline. The marker
        ``PROBE_RC=<exit>`` makes the result robust against console noise.
        """
        cmd = f"(nc -z -w {timeout} {host} {port}; echo PROBE_RC=$?)"
        output = self._device.execute_command(cmd)
        for token in output.split():
            if token.startswith("PROBE_RC="):
                try:
                    return int(token.split("=", 1)[1]) == 0
                except ValueError:
                    return False
        return False
