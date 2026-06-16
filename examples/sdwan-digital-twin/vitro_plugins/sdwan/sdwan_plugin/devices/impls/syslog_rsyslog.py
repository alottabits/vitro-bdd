"""SyslogConfig capability for the digital-twin Linux containers (rsyslog drop-in).

Mirrors the host-syslog shape used by the real testbeds: write a single rsyslog
drop-in (``/etc/rsyslog.d/50-collector.conf``) with ``*.* @host:port`` forward
actions and restart rsyslog; ``get`` parses it back. In the digital twin the log
collector also watches the docker container logs, so VM-side forwarding is rarely
exercised — this exists so the Linux container drivers satisfy the ``syslog``
member that the traffic-controller / QoE-client archetypes now require.

Depends only on the device handle's ``execute_command`` + ``device_name``, so the
one impl serves both twin drivers (the traffic controller and the QoE client)
without importing either concrete driver.
"""

from __future__ import annotations

import re
import shlex
from typing import TYPE_CHECKING, Protocol

from testprotocols.models.sdwan_appliance import SyslogServer

if TYPE_CHECKING:

    class _SshDevice(Protocol):
        """Minimal handle the impl depends on (a Linux container over a console)."""

        @property
        def device_name(self) -> str: ...

        def execute_command(self, cmd: str, timeout: int = -1) -> str: ...


_COLLECTOR_CONF = "/etc/rsyslog.d/50-collector.conf"

# An rsyslog forward action target: ``@host:port`` (UDP) or ``@@host:port`` (TCP).
_FORWARD_RE = re.compile(r"@@?([^:@\s]+):(\d+)")


class LinuxSyslogForwardingImpl:
    """Satisfies ``testprotocols.syslog_config.SyslogConfig`` via an rsyslog drop-in."""

    def __init__(self, device: "_SshDevice") -> None:
        self._device = device

    def set_syslog_servers(self, servers: list[SyslogServer]) -> None:
        """Replace the forwarding drop-in with *servers* (empty list ⇒ disable)."""
        device = self._device
        if not servers:
            device.execute_command(f"rm -f {_COLLECTOR_CONF}")
            device.execute_command("service rsyslog restart 2>/dev/null || true")
            return
        # One forward action per server, rendered as a SINGLE-LINE command:
        # these run over an interactive pexpect console that echo-matches the exact
        # command line, so a literal newline (which would trip the shell's PS2
        # continuation prompt) must not appear in the command text. `printf '%s\n'`
        # emits each arg on its own line without a newline in the command itself.
        lines = " ".join(shlex.quote(f"*.* @{s.host}:{s.port}") for s in servers)
        device.execute_command(f"printf '%s\\n' {lines} > {_COLLECTOR_CONF}")
        device.execute_command("service rsyslog restart 2>/dev/null || true")

    def get_syslog_servers(self) -> list[SyslogServer]:
        """Return the destinations parsed from the drop-in (absent file ⇒ ``[]``)."""
        out = self._device.execute_command(f"cat {_COLLECTOR_CONF} 2>/dev/null || true")
        servers: list[SyslogServer] = []
        for line in out.splitlines():
            match = _FORWARD_RE.search(line)
            if match:
                servers.append(SyslogServer(host=match.group(1), port=int(match.group(2))))
        return servers
