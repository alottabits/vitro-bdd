"""Kamailio + RTPEngine SIP server device driver.

Adapted from boardfarm3/devices/kamailio.py. Implements
testprotocols.SipServer over a local_cmd (docker exec) connection to
the ``sipcenter`` container from the SIP testbed compose file.

This driver rides on sipcenter v1.3.0's capabilities:

* ``init.sh`` in the image owns all start-up sequencing (Kamailio start,
  RTPEngine start, rsyslog piping of kamailio logs into
  ``/var/log/kamailio/kamailio.log``).  The driver does not second-guess
  it — ``vitro_device_boot`` only waits for ``kamcmd core.uptime`` to
  become responsive.
* The dialog module is loaded, so ``kamcmd dlg.stats_active`` is the
  authoritative source of active-call counts.
* ``rtpengine-ctl`` is on PATH, so RTPEngine stats come from
  ``rtpengine-ctl list numsessions``.
* Kamailio's JSONRPC HTTP interface is exposed on port 8080, used for
  MWI / presence publish + subscribe calls (``pua.publish``,
  ``pua.subscribe``).

The voicemail sidecar container (``voicemail``) is reached via
``subprocess.run(["docker", "exec", "voicemail", ...])`` from the
orchestrator host, since the driver's own connection targets
``sipcenter`` and not ``voicemail``.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import time
from argparse import Namespace
from typing import Any

import pexpect

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.exceptions import SCPConnectionError
from vitro.libraries.connections.local_cmd import LocalCmd
from vitro.libraries.vitro_pexpect import VitroPexpect

from . import _linux_iface as _iface
from ._connect import _normalize_prompt, close_console, open_console

logger = logging.getLogger(__name__)


class KamailioSipServer(VitroDevice):
    """Kamailio SIP server device driver."""

    device_type = "linux_sip_server"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._ipv4 = config.get("ipv4_addr")
        self._ipv6 = config.get("ipv6_addr")
        # SipServerDevice.aor_domain — the host part callers should embed in
        # AORs targeting this server. Defaults to the bare hostname served by
        # this testbed's sip-dns (``sipcenter``); override per-deployment via
        # the inventory ``aor_domain`` config key.
        self.aor_domain: str = config.get("aor_domain", "sipcenter")
        self.sip_server = self._SipServerImpl(self)
        # SipServerDevice archetype additionally requires pcap and
        # file_transfer capability namespaces. Wrapped here over the
        # substrate's native methods so the driver structurally
        # satisfies SipServerDevice for tests that need to capture
        # SIP signalling pcaps or pull voicemail / log files off
        # the server.
        self.pcap = self._PcapCaptureImpl(self)
        self.file_transfer = self._FileTransferImpl(self)

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Boot hook: connect and wait for Kamailio to become responsive.

        The sipcenter v1.3.0 image's ``init.sh`` handles all start-up
        sequencing (Kamailio, RTPEngine, rsyslog).  The driver just polls
        ``kamcmd core.uptime`` until it returns — bounded 60s.
        """
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            out = self.execute_command("kamcmd core.uptime 2>&1 || true")
            if "uptime" in out:
                logger.info("%s booted (Kamailio responsive)", self.device_name)
                return
            time.sleep(2)
        raise RuntimeError("sipcenter kamailio did not become responsive within 60s")

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        logger.info("%s configure (noop)", self.device_name)

    def close(self) -> None:
        close_console(self._console)
        self._console = None

    # ------------------------------------------------------------------
    # Connectivity + helpers (called by inner template impls)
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

    def start_tcpdump(
        self,
        interface: str,
        port: str | None,
        output_file: str = "pkt_capture.pcap",
        filters: dict[str, str] | None = None,
        additional_filters: str | None = "",
    ) -> str:
        return _iface.start_tcpdump(
            self._require_console(),
            interface,
            port,
            output_file=output_file,
            filters=filters,
            additional_filters=additional_filters,
        )

    def stop_tcpdump(self, process_id: str) -> None:
        _iface.stop_tcpdump(self._require_console(), process_id)

    def tshark_read_pcap(
        self,
        fname: str,
        additional_args: str | None = None,
        timeout: int = 30,
        rm_pcap: bool = False,
    ) -> str:
        return _iface.tshark_read_pcap(
            self._require_console(), fname, additional_args, timeout, rm_pcap
        )

    def delete_file(self, filename: str) -> None:
        _iface.delete_file(self._require_console(), filename)

    def scp_device_file_to_local(self, local_path: str, source_path: str) -> None:
        """Copy a file from the SIP server to local via SCP."""
        username = self._config["username"]
        password = self._config["password"]
        ipaddr = self._config["ipaddr"]
        port = self._config.get("port", "22")
        prompt = _normalize_prompt(self._config.get("shell_prompt"))
        remote = f"{username}@{ipaddr}:{source_path}"
        args = [
            f"-P {port}",
            "-o StrictHostKeyChecking=no",
            "-o UserKnownHostsFile=/dev/null",
            "-o ServerAliveInterval=60",
            "-o ServerAliveCountMax=5",
            remote,
            local_path,
        ]
        session = LocalCmd(
            f"{self.device_name}.scp",
            "scp",
            save_console_logs="",
            args=args,
            shell_prompt=prompt,
        )
        session.setwinsize(24, 80)
        match_index = session.expect(
            [" password:", r"\d+%", pexpect.TIMEOUT, pexpect.EOF],
            timeout=20,
        )
        if match_index in (2, 3):
            msg = f"Failed to perform SCP from {remote} to {local_path}"
            raise SCPConnectionError(msg)
        if match_index == 0:
            session.sendline(password)
        session.expect(pexpect.EOF, timeout=90)
        if session.wait() != 0:
            msg = f"Failed to SCP file from {remote} to {local_path}"
            raise SCPConnectionError(msg)

    class _SipServerImpl:
        def __init__(self, device: "KamailioSipServer") -> None:
            self._device = device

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
            """Return AoR list from ``kamcmd ul.dump``.

            pexpect's execute_command may prepend the command echo to the
            output.  Strip any leading non-JSON text so callers can search
            for phone numbers reliably.
            """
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
            """Return the exact number of currently active dialogs.

            Uses ``kamcmd dlg.stats_active`` — the dialog module is loaded
            in sipcenter v1.3.0.  Output looks like
            ``{ starting: 0 ongoing: 1 connecting: 0 ... }``; we parse the
            ``ongoing`` integer.
            """
            out = self._device.execute_command("kamcmd dlg.stats_active 2>&1 || true")
            m = re.search(r"ongoing:\s*(\d+)", out)
            return int(m.group(1)) if m else 0

        def get_rtpengine_stats(self) -> dict:
            """Return RTPEngine session counters via ``rtpengine-ctl``."""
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
            """Grep the rsyslog-written kamailio log for *message_type*.

            sipcenter v1.3.0 pipes Kamailio syslog into
            ``/var/log/kamailio/kamailio.log`` via rsyslog, so this is the
            authoritative source.  Polls for up to *timeout* seconds.
            """
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                out = self._device.execute_command(
                    "tail -n 1000 /var/log/kamailio/kamailio.log 2>/dev/null || true"
                )
                if since is not None:
                    # Keep only lines after the *since* marker.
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
            """Return the number of unheard voicemail messages for *user*.

            Shells out to the ``voicemail`` sidecar container because the
            driver's SIP connection targets ``sipcenter``.  Parses the
            ``voicemail show users`` table, matching the mailbox column
            against *user*.
            """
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
                # Columns: Context   Mbox   User   Zone   NewMsg
                parts = line.split()
                if len(parts) >= 5 and parts[1] == user:
                    try:
                        return int(parts[-1])
                    except ValueError:
                        continue
            return 0

        def clear_voicemail(self, user: str) -> None:
            """Delete all messages for *user* in the default context.

            Asterisk has no clean "clear" verb; this removes the mailbox's
            on-disk message spool directly.
            """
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
            """Return {waiting, new, old} from the ``presentity`` table."""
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
            """POST a JSON-RPC *payload* to Kamailio's HTTP endpoint.

            Runs ``curl`` via the existing ``docker exec sipcenter`` channel
            rather than posting from the host — the host cannot route into
            the Raikou sip-segment (172.25.1.0/24). Kamailio's
            ``listen=tcp:<KAM_LISTEN_IPv4>:8080`` directive binds
            exclusively to the sip-segment IP, so 127.0.0.1:8080 refuses
            the connection. Point at the container's actual IP.
            """
            ipv4 = self._device._ipv4 or "172.25.1.5"
            payload_json = json.dumps(payload)
            # Single-quote wrap for shell; JSON uses only double quotes so
            # the inner body is safe to nest inside single quotes.
            self._device.execute_command(
                f"curl -fsS -X POST http://{ipv4}:8080/ "
                f"-H 'Content-Type: application/json' "
                f"-d '{payload_json}' >/dev/null"
            )

        def set_mwi_status(self, aor: str, waiting: bool) -> None:
            """Publish a ``message-summary`` event via Kamailio JSONRPC.

            ``aor`` is the full target SIP URI (``sip:user@host``). Callers
            pass the phone's own AOR — typically ``phone.aors[0]`` — so the
            presentity_uri matches what pjsua's MWI SUBSCRIBE recorded in
            kamailio's ``active_watchers`` row. An AOR that doesn't match
            the watcher row's presentity_uri silently fails to dispatch
            the NOTIFY.
            """
            # Use real CR+LF bytes — json.dumps will encode them as the JSON
            # escape sequences \r\n, which kamailio's JSON parser decodes
            # back to CRLF bytes before handing the body to presence_mwi.
            # presence_mwi's mwi_publ_handl() validates the body for proper
            # CRLF line terminators (per RFC 3842) and rejects bodies that
            # contain literal backslashes with "check of body <…> failed".
            body = (
                f"Messages-Waiting: {'yes' if waiting else 'no'}\r\n"
                f"Voice-Message: {1 if waiting else 0}/0 (0/0)\r\n"
            )
            # The "sender" URI (params[6]) is the AOR's domain, addressed as
            # a bare sip:host. Derive it by snipping the user-part off ``aor``.
            sender_uri = f"sip:{aor.split('@', 1)[-1]}"
            self._post_jsonrpc(
                {
                    "jsonrpc": "2.0",
                    "method": "pua.publish",
                    "params": [
                        aor,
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
            """Return the current presence status string for *user*.

            Queries the ``presentity`` table for the ``presence`` event
            body and maps ``<basic>open</basic>`` → "online" and
            ``<basic>closed</basic>`` → "offline".  Returns "unknown" if
            no row is present.
            """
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
            """Create a presence subscription from *watcher* to *watched*.

            Uses Kamailio's ``pua.subscribe`` JSONRPC method.  If the
            method signature differs in a given Kamailio release, this
            will raise via ``raise_for_status``; fix the param list then.
            """
            domain = self._device.aor_domain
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
            """Publish a ``presence`` PIDF document for *user*.

            Maps vitro's presence string to a PIDF ``<basic>`` value:
            "online"/"available" → "open", everything else → "closed".
            """
            domain = self._device.aor_domain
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
            """Send a SIP MESSAGE to an offline user (for later delivery).

            MVP stub: a complete implementation requires a SIP UAC capable
            of emitting MESSAGE requests on behalf of *from_user*, which
            the current pjsua integration does not expose to the server
            driver.  Full implementation is tracked in sub-project 4 of
            the SIP telephony capability upgrade plan.

            Raising NotImplementedError still satisfies the abstract-method
            contract at class-definition time (the method IS defined);
            only callers trying to exercise it hit the error.
            """
            raise NotImplementedError(
                "send_offline_message requires a SIP UAC that can emit "
                "MESSAGE requests; pending sub-project 4 of the SIP "
                "capability upgrade plan."
            )

        def get_offline_messages(self, user: str) -> list[dict]:
            """Return pending MESSAGE requests addressed to *user*.

            Queries Kamailio's ``silo`` table (populated by the msilo
            module when MESSAGEs arrive for offline users).
            """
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
            """Delete all rows in ``silo`` addressed to *user*."""
            self._device.execute_command(
                "mysql -uroot -p$KAM_DB_PWD kamailio -e "
                f"\"DELETE FROM silo WHERE username='{user}'\" "
                "2>/dev/null || true"
            )

    # --------------------------------------------------------------------- #
    # PcapCapture capability — required by the SipServerDevice archetype.
    # All methods delegate to the substrate's native implementations.
    # --------------------------------------------------------------------- #

    class _PcapCaptureImpl:
        """Concrete PcapCapture capability over the substrate's native methods."""

        def __init__(self, device: "KamailioSipServer") -> None:
            self._device = device

        def start_tcpdump(
            self,
            interface: str,
            port: str | None,
            output_file: str = "pkt_capture.pcap",
            filters: dict[str, str] | None = None,
            additional_filters: str | None = "",
        ) -> str:
            return self._device.start_tcpdump(
                interface,
                port,
                output_file,
                filters,
                additional_filters,
            )

        def stop_tcpdump(self, process_id: str) -> None:
            self._device.stop_tcpdump(process_id)

        def tshark_read_pcap(
            self,
            fname: str,
            additional_args: str | None = None,
            timeout: int = 30,
            rm_pcap: bool = False,
        ) -> str:
            return self._device.tshark_read_pcap(
                fname, additional_args, timeout, rm_pcap
            )

    # --------------------------------------------------------------------- #
    # FileTransfer capability — required by the SipServerDevice archetype.
    # All methods delegate to the substrate's native methods.
    # --------------------------------------------------------------------- #

    class _FileTransferImpl:
        """Concrete FileTransfer capability over the substrate's native methods."""

        def __init__(self, device: "KamailioSipServer") -> None:
            self._device = device

        def delete_file(self, filename: str) -> None:
            self._device.delete_file(filename)

        def scp_device_file_to_local(self, local_path: str, source_path: str) -> None:
            self._device.scp_device_file_to_local(local_path, source_path)
