"""Pjsua SIP phone capability implementation."""

from __future__ import annotations

import logging
import re
import time
from contextlib import suppress
from typing import TYPE_CHECKING

import pexpect

if TYPE_CHECKING:
    from ..pjsua_phone import PjsuaPhone

logger = logging.getLogger(__name__)

_PJSUA_BIN = "/root/pjsua"
_PJSUA_CONFIG = "/root/pjsip.conf"
_POLL_INTERVAL_S = 0.5
_PJSUA_PROMPT = ">>>"
_YOU_HAVE_0_ACTIVE_CALL = "You have 0 active call"

_MWI_NOTIFY_RE = re.compile(
    r"Messages-Waiting\s*:\s*(yes|no)",
    re.IGNORECASE,
)
_OFFLINE_MESSAGE_RE = re.compile(r"MESSAGE\s+sip:[^\s]+\s+SIP/2\.0", re.IGNORECASE)


def _pjsua_cmdline(
    number: str,
    sipserver_fqdn: str,
    sipserver_registrar_host: str | None,
) -> str:
    """Render pjsua config-file contents for a single phone."""
    registrar_host = sipserver_registrar_host or sipserver_fqdn
    return (
        f"--id sip:{number}@{sipserver_fqdn} "
        f"--registrar sip:{registrar_host} "
        f"--realm * --username {number} --password 1234 "
        f"--null-audio --max-calls=1 --mwi "
        f"--log-level=4 --app-log-level=4"
    )


class PjsuaSipPhoneImpl:
    """Inner class implementing the SipPhone template against a PjsuaPhone."""

    def __init__(self, device: PjsuaPhone, *, number: str = "") -> None:
        self._device = device
        # SipPhone.number / .aors (testprotocols 0.8): line identity lives on
        # the capability. aors is populated in phone_config() once the server
        # FQDN is known. Single-line phone; multi-line testbeds would append.
        self.number: str = number
        self.aors: list[str] = []
        # Presence + MWI + offline-message state — maintained in-memory
        # because pjsua's interactive console does not expose these
        # observables directly.
        self._local_presence: str = "online"
        self._mwi_state: bool = False
        self._last_register_time: float = 0.0

    @property
    def _con(self):
        return self._device._console

    def phone_config(self, ipv6_flag: bool, sipserver_fqdn: str = "") -> None:
        """Write pjsip.conf so pjsua registers against *sipserver_fqdn*."""
        device = self._device
        device._sipserver_fqdn = sipserver_fqdn
        self.aors = [f"sip:{self.number}@{sipserver_fqdn}"]
        cfg = _pjsua_cmdline(
            number=self.number,
            sipserver_fqdn=sipserver_fqdn,
            sipserver_registrar_host=device.sipserver_registrar_host,
        )
        device.execute_command(f"printf '%s\\n' {cfg!r} > {_PJSUA_CONFIG}")

    def phone_start(self) -> None:
        """Start pjsua in the foreground of the pexpect console."""
        device = self._device
        con = self._con
        self._mwi_state = False
        self._local_presence = "online"
        con.sendline(f"{_PJSUA_BIN} --config-file {_PJSUA_CONFIG}")
        idx = con.expect([_PJSUA_PROMPT, "Error", pexpect.TIMEOUT], timeout=20)
        if idx != 0:
            raise RuntimeError(
                f"{device.device_name}: pjsua did not start "
                f"(idx={idx}, before={con.before!r})"
            )
        device.phone_started = True
        self._last_register_time = time.monotonic()

    def phone_kill(self) -> None:
        """Quit pjsua (gracefully with 'q') and return to the bash prompt."""
        device = self._device
        con = self._con
        if device.phone_started:
            try:
                con.sendline("q")
                con.expect(con._shell_prompt, timeout=10)
            except Exception:  # noqa: BLE001
                with suppress(Exception):
                    con.sendcontrol("c")
                    con.expect(con._shell_prompt, timeout=5)
        device.phone_started = False

    def _validate_state(self, pattern: str, timeout: int = 3) -> bool:
        con = self._con
        try:
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=timeout)
            con.expect(pattern, timeout=timeout)
            return True
        except pexpect.TIMEOUT:
            return False
        except pexpect.EOF:
            return False

    def _buffer_snapshot(self) -> str:
        con = self._con
        try:
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=2)
        except (pexpect.TIMEOUT, pexpect.EOF):
            pass
        raw = getattr(con, "before", None)
        if raw is None:
            return ""
        if isinstance(raw, bytes):
            return raw.decode("utf-8", errors="replace")
        return str(raw)

    def off_hook(self) -> None:
        logger.debug("%s off_hook (no-op)", self._device.device_name)

    def on_hook(self) -> None:
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("h")
        con.expect(_PJSUA_PROMPT, timeout=10)

    def dial(self, sequence: str) -> None:
        fqdn = getattr(self._device, "_sipserver_fqdn", "sipcenter.boardfarm.com")
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("m")
        con.expect(r"Make call", timeout=5)
        con.sendline(f"sip:{sequence}@{fqdn}")
        con.expect(_PJSUA_PROMPT, timeout=10)

    def answer(self) -> bool:
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("a")
        idx = con.expect(
            [r"Answer with code", "No pending incoming call"], timeout=5
        )
        if idx == 1:
            return False
        con.sendline("200")
        con.expect(_PJSUA_PROMPT, timeout=10)
        return True

    def is_idle(self) -> bool:
        return self._validate_state(_YOU_HAVE_0_ACTIVE_CALL)

    def is_dialing(self) -> bool:
        return self._validate_state(r"\[EARLY\]")

    def is_ringing(self) -> bool:
        return self._validate_state(r"\[INCOMING\]")

    def is_connected(self) -> bool:
        return self._validate_state("CONFIRMED")

    def is_playing_dialtone(self) -> bool:
        return self.is_idle()

    def is_call_ended(self) -> bool:
        return self._validate_state("DISCONNECTED")

    def is_line_busy(self) -> bool:
        return self._validate_state("DISCONNECTED")

    def is_call_not_answered(self) -> bool:
        return self._validate_state("DISCONNECTED")

    def detect_dialtone(self) -> bool:
        return self.is_playing_dialtone()

    def reply_with_code(self, code: int) -> None:
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("a")
        con.expect(r"Answer with code", timeout=5)
        con.sendline(str(code))
        con.expect(_PJSUA_PROMPT, timeout=5)

    def wait_for_state(self, state: str, timeout: int = 10) -> bool:
        _state_map = {
            "idle": self.is_idle,
            "dialing": self.is_dialing,
            "ringing": self.is_ringing,
            "connected": self.is_connected,
            "dialtone": self.is_playing_dialtone,
            "call_ended": self.is_call_ended,
            "busy": self.is_line_busy,
            "not_answered": self.is_call_not_answered,
            "hold": self.is_onhold,
        }
        predicate = _state_map.get(state)
        if predicate is None:
            raise ValueError(f"Unknown SIP phone state: {state!r}")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(_POLL_INTERVAL_S)
        return False

    def press_buttons(self, buttons: str) -> None:
        self.dial(buttons)

    def place_call_onhold(self) -> None:
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("H")
        con.expect(_PJSUA_PROMPT, timeout=10)

    def place_call_offhold(self) -> None:
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("v")
        con.expect(_PJSUA_PROMPT, timeout=10)

    def is_onhold(self) -> bool:
        return self._validate_state(r"status is (Local|Remote) hold")

    def toggle_call(self) -> None:
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("]")
        con.expect(_PJSUA_PROMPT, timeout=5)
        if self.is_onhold():
            con.sendline("v")
        else:
            con.sendline("H")
        con.expect(_PJSUA_PROMPT, timeout=10)

    def merge_two_calls(self) -> None:
        raise NotImplementedError(
            "pjsua UA lacks native conference; kamailio hosts "
            "conference bridges in this architecture — merge two calls "
            "server-side via the SipServer driver instead."
        )

    def answer_waiting_call(self) -> None:
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("H")
        con.expect(_PJSUA_PROMPT, timeout=10)
        con.sendline("a")
        con.expect(r"Answer with code", timeout=5)
        con.sendline("200")
        con.expect(_PJSUA_PROMPT, timeout=10)

    def reject_waiting_call(self) -> None:
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("a")
        con.expect(r"Answer with code", timeout=5)
        con.sendline("603")
        con.expect(_PJSUA_PROMPT, timeout=10)

    def is_call_waiting(self) -> bool:
        return self._validate_state("incoming")

    def hook_flash(self) -> None:
        con = self._con
        con.sendline("")
        con.expect(_PJSUA_PROMPT, timeout=5)
        con.sendline("]")
        con.expect(_PJSUA_PROMPT, timeout=10)

    def press_R_button(self) -> None:
        self.hook_flash()

    def is_incall_dialing(self) -> bool:
        return self._validate_state(r"\[EARLY\]")

    def is_incall_connected(self) -> bool:
        return self._validate_state("CONFIRMED")

    def is_incall_playing_dialtone(self) -> bool:
        return self.is_incall_dialing()

    def is_code_ended(self) -> bool:
        return True

    def is_in_conference(self) -> bool:
        return self._validate_state(
            r"You have [2-9]\d* active call"
        ) and self._validate_state("CONFIRMED", timeout=2)

    def has_off_hook_warning(self) -> bool:
        return False

    def has_mwi_indicator(self) -> bool:
        buf = self._buffer_snapshot()
        matches = _MWI_NOTIFY_RE.findall(buf)
        if matches:
            self._mwi_state = matches[-1].strip().lower() == "yes"
        return self._mwi_state

    def check_voicemail(self) -> None:
        self.dial("*97")

    def is_away(self) -> bool:
        return self._local_presence == "away"

    def set_presence(self, status: str) -> None:
        self._local_presence = status
        con = self._con
        with suppress(Exception):
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=2)
            con.sendline(f"u {status}")
            con.expect(_PJSUA_PROMPT, timeout=2)

    def has_pending_offline_message(self) -> bool:
        if self._last_register_time == 0.0:
            return False
        buf = self._buffer_snapshot()
        return bool(_OFFLINE_MESSAGE_RE.search(buf))

    # --- SipPhoneWhiteBox ---
    def has_rtp_udp_bindings(self) -> bool:
        con = self._con
        con.sendline("netstat -un | grep -E ':(400[0-9]|40[1-9][0-9]|4[1-9][0-9]{2})'")
        con.expect(con._shell_prompt, timeout=2)
        return "udp" in con.before.lower()
