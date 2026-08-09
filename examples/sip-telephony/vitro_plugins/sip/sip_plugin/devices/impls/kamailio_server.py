"""Kamailio SIP server capability implementation."""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..kamailio_sip_server import KamailioSipServer

logger = logging.getLogger(__name__)


class KamailioSipServerImpl:
    """Kamailio SIP server capability implementation."""

    def __init__(self, device: KamailioSipServer, *, aor_domain: str = "sipcenter") -> None:
        self._device = device
        # SipServer.aor_domain (testprotocols 0.8): AOR host-part identity
        # lives on the capability.
        self.aor_domain: str = aor_domain

    @property
    def name(self) -> str:
        return self._device.device_name

    @property
    def ipv4_addr(self) -> str | None:
        return self._device._ipv4

    @property
    def ipv6_addr(self) -> str | None:
        return self._device._ipv6

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start Kamailio via the image's service wrapper."""
        self._device.execute_command("service kamailio start")

    def stop(self) -> None:
        """Stop Kamailio via the image's service wrapper."""
        self._device.execute_command("service kamailio stop")

    def restart(self) -> None:
        """Restart Kamailio via the image's service wrapper."""
        self._device.execute_command("service kamailio restart")

    def get_status(self) -> str:
        """Return "Running" or "Stopped" based on kamcmd responsiveness."""
        out = self._device.execute_command("kamcmd core.uptime 2>&1 || true")
        return "Running" if "uptime" in out else "Stopped"

    # ------------------------------------------------------------------
    # User / registration management
    # ------------------------------------------------------------------

    def get_online_users(self) -> str:
        out = self._device.execute_command("kamcmd ul.dump 2>&1; true")
        brace_idx = out.find("{")
        return out[brace_idx:] if brace_idx >= 0 else out

    def add_user(self, user: str, password: str | None = None) -> None:
        pw = password or "1234"
        self._device.execute_command(f"kamctl add {user} {pw}")

    def remove_endpoint(self, endpoint: str) -> None:
        self._device.execute_command(f"kamctl rm {endpoint}")

    def allocate_number(self, number: str | None = None) -> str:
        assigned = number or "4000"
        self.add_user(assigned)
        return assigned

    def get_expire_timer(self) -> int:
        out = self._device.execute_command(
            "kamcmd cfg.get registrar default_expires"
        )
        m = re.search(r"\d+", out)
        return int(m.group(0)) if m else 0

    def set_expire_timer(self, to_timer: int = 60) -> None:
        self._device.execute_command(
            f"kamcmd cfg.set_now_int registrar default_expires {to_timer}"
        )

    # ------------------------------------------------------------------
    # Call / media observability
    # ------------------------------------------------------------------

    def get_active_calls(self) -> int:
        out = self._device.execute_command("kamcmd dlg.stats_active 2>&1 || true")
        m = re.search(r"ongoing:\s*(\d+)", out)
        return int(m.group(1)) if m else 0

    def get_rtpengine_stats(self) -> dict:
        out = self._device.execute_command(
            "rtpengine-ctl list numsessions 2>&1 || true"
        )
        total = 0
        m = re.search(r"Current sessions total:\s*(\d+)", out)
        if m:
            total = int(m.group(1))
        return {"engaged": total > 0, "sessions": total}

    def verify_sip_message(
        self,
        message_type: str,
        since: Any = None,
        timeout: int = 5,
    ) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            out = self._device.execute_command(
                "tail -n 1000 /var/log/kamailio/kamailio.log 2>/dev/null || true"
            )
            if since is not None:
                idx = out.rfind(str(since))
                if idx >= 0:
                    out = out[idx:]
            if message_type in out:
                return True
            time.sleep(0.5)
        return False

    # ------------------------------------------------------------------
    # Voicemail (v0.2.0+)
    # ------------------------------------------------------------------

    def get_voicemail_count(self, user: str) -> int:
        result = subprocess.run(
            [
                "docker",
                "exec",
                "voicemail",
                "asterisk",
                "-rx",
                "voicemail show users",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[1] == user:
                try:
                    return int(parts[-1])
                except ValueError:
                    continue
        return 0

    def clear_voicemail(self, user: str) -> None:
        subprocess.run(
            [
                "docker",
                "exec",
                "voicemail",
                "bash",
                "-c",
                f"rm -rf /var/spool/asterisk/voicemail/default/{user}/INBOX/* "
                f"/var/spool/asterisk/voicemail/default/{user}/Old/*",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    # ------------------------------------------------------------------
    # MWI — Message Waiting Indication (v0.2.0+)
    # ------------------------------------------------------------------

    def get_mwi_status(self, user: str) -> dict:
        out = self._device.execute_command(
            "mysql -uroot -p$KAM_DB_PWD kamailio -N -B -e "
            f"\"SELECT body FROM presentity WHERE username='{user}' "
            "AND event='message-summary' LIMIT 1\" 2>/dev/null || true"
        )
        tail = out.lower().split("messages-waiting:", 1)[-1][:8]
        waiting = "yes" in tail
        m = re.search(r"Voice-Message:\s*(\d+)/(\d+)", out)
        new_count = int(m.group(1)) if m else 0
        old_count = int(m.group(2)) if m else 0
        return {"waiting": waiting, "new": new_count, "old": old_count}

    def _post_jsonrpc(self, payload: dict) -> None:
        ipv4 = self._device._ipv4 or "172.25.1.5"
        payload_json = json.dumps(payload)
        self._device.execute_command(
            f"curl -fsS -X POST http://{ipv4}:8080/ "
            f"-H 'Content-Type: application/json' "
            f"-d '{payload_json}' >/dev/null"
        )

    def set_mwi_status(self, user: str, waiting: bool) -> None:
        # ``user`` is the target AOR (e.g. "sip:1000@sipcenter"); the parameter
        # name matches the SipServer protocol.
        body = (
            f"Messages-Waiting: {'yes' if waiting else 'no'}\r\n"
            f"Voice-Message: {1 if waiting else 0}/0 (0/0)\r\n"
        )
        sender_uri = f"sip:{user.split('@', 1)[-1]}"
        self._post_jsonrpc(
            {
                "jsonrpc": "2.0",
                "method": "pua.publish",
                "params": [
                    user,
                    "3600",
                    "message-summary",
                    "application/simple-message-summary",
                    ".",
                    ".",
                    sender_uri,
                    ".",
                    body,
                ],
                "id": 1,
            }
        )

    # ------------------------------------------------------------------
    # Presence (v0.2.0+)
    # ------------------------------------------------------------------

    def get_user_presence(self, user: str) -> str:
        out = self._device.execute_command(
            "mysql -uroot -p$KAM_DB_PWD kamailio -N -B -e "
            f"\"SELECT body FROM presentity WHERE username='{user}' "
            "AND event='presence' LIMIT 1\" 2>/dev/null || true"
        )
        if not out.strip():
            return "unknown"
        m = re.search(r"<basic>\s*(\w+)\s*</basic>", out)
        if not m:
            return "unknown"
        basic = m.group(1).lower()
        if basic == "open":
            return "online"
        if basic == "closed":
            return "offline"
        return basic

    def subscribe_to_user(self, watcher: str, watched: str) -> None:
        domain = self.aor_domain
        self._post_jsonrpc(
            {
                "jsonrpc": "2.0",
                "method": "pua.subscribe",
                "params": [
                    f"sip:{watcher}@{domain}",
                    f"sip:{watched}@{domain}",
                    "presence",
                    "3600",
                ],
                "id": 1,
            }
        )

    def notify_presence(self, user: str, status: str) -> None:
        domain = self.aor_domain
        basic = "open" if status.lower() in ("online", "available") else "closed"
        pidf = (
            "<?xml version='1.0' encoding='UTF-8'?>"
            "<presence xmlns='urn:ietf:params:xml:ns:pidf' "
            f"entity='sip:{user}@{domain}'>"
            f"<tuple id='t1'><status><basic>{basic}</basic></status>"
            f"<note>{status}</note></tuple></presence>"
        )
        self._post_jsonrpc(
            {
                "jsonrpc": "2.0",
                "method": "pua.publish",
                "params": [
                    f"sip:{user}@{domain}",
                    "3600",
                    "presence",
                    "application/pidf+xml",
                    ".",
                    ".",
                    f"sip:{domain}",
                    ".",
                    pidf,
                ],
                "id": 1,
            }
        )

    # ------------------------------------------------------------------
    # Offline SIP MESSAGE (v0.2.0+)
    # ------------------------------------------------------------------

    def send_offline_message(
        self,
        from_user: str,
        to_user: str,
        body: str,
    ) -> bool:
        raise NotImplementedError(
            "send_offline_message requires a SIP UAC that can emit "
            "MESSAGE requests; pending sub-project 4 of the SIP "
            "capability upgrade plan."
        )

    def get_offline_messages(self, user: str) -> list[dict]:
        out = self._device.execute_command(
            "mysql -uroot -p$KAM_DB_PWD kamailio -N -B -e "
            f'"SELECT src_addr, body, inc_time FROM silo '
            f"WHERE username='{user}'\" 2>/dev/null || true"
        )
        messages: list[dict] = []
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                messages.append(
                    {
                        "from": parts[0],
                        "body": parts[1],
                        "timestamp": parts[2],
                    }
                )
        return messages

    def clear_offline_messages(self, user: str) -> None:
        self._device.execute_command(
            "mysql -uroot -p$KAM_DB_PWD kamailio -e "
            f"\"DELETE FROM silo WHERE username='{user}'\" "
            "2>/dev/null || true"
        )
