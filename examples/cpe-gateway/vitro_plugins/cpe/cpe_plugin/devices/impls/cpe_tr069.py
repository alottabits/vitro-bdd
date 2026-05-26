"""Tr069Client implementation for the prplOS iCWMPD CWMP daemon.

Satisfies ``testprotocols.tr069_client.Tr069Client`` by routing through
iCWMPD's ubus interface and its UCI configuration. All methods run
against the parent device's serial console (picocom + execute_command).
"""

from __future__ import annotations

from typing import Any


class IcwmpdTr069Client:
    """``Tr069Client`` impl for prplOS iCWMPD over ubus + UCI.

    All four contract methods route through the CPE's serial console:

    * ``get_id`` reads ``cwmp.cpe.userid`` via UCI; this is the same
      OUI-ProductClass-SerialNumber tuple the CWMP daemon embeds in its
      Inform header, so the value matches the ACS's per-CPE record
      key by construction. Cached on first read.
    * ``force_inform`` calls ``ubus call tr069 inform``, which makes
      iCWMPD open a fresh CWMP session immediately and drain any
      ACS-side queued tasks on the back of that session.
    * ``is_tr069_connected`` and ``get_tr069_log`` round-trip through
      ubus/logread.
    """

    def __init__(self, device: Any) -> None:
        self._device = device
        self._cached_id: str | None = None

    def get_id(self) -> str:
        if self._cached_id is None:
            self._cached_id = self._device.execute_command(
                "uci get cwmp.cpe.userid"
            ).strip()
        return self._cached_id

    def force_inform(self) -> None:
        # `ubus call tr069 inform` returns {"status": 1, "info": "Session started"}
        # on success; we don't bother parsing because the meaningful signal
        # (registration with the ACS) is observed on the ACS side.
        self._device.execute_command("ubus call tr069 inform")

    def is_tr069_connected(self) -> bool:
        # iCWMPD exposes its current session state via ubus tr069 status;
        # a "connected" line in its output means an active CWMP session.
        out = self._device.execute_command("ubus call tr069 status 2>&1 || true")
        return '"status"' in out and "Connected" in out

    def get_tr069_log(self) -> list[str]:
        # iCWMPD logs to syslog; logread surfaces the recent ring buffer.
        out = self._device.execute_command(
            "logread 2>/dev/null | grep -iE 'cwmp|icwmpd'"
        )
        return out.splitlines()
