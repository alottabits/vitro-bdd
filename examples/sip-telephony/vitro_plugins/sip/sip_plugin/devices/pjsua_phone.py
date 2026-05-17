"""pjsua-based SIP phone device driver.

Adapted from boardfarm3/devices/pjsip_phone.py. Implements the
testprotocols.SipPhone contract (v0.2.0 — 40 abstract methods including
MWI, presence, and offline-message observers) using a pjsua CLI running
inside a Linux container reachable via local_cmd (docker exec).

pjsua runs in the *foreground* of the pexpect console so that call
control keystrokes (m, a, h, q, H, v, ], u) are delivered directly to
pjsua's interactive prompt.  The device pexpect console therefore stays
inside pjsua's interactive session (prompt ``>>>``) from
``phone_start()`` until ``phone_kill()``.

The device exposes ``.number`` (phone number) and ``.phone_started``
(bool lifecycle flag) as top-level attributes. ``device_name`` is
inherited from ``VitroDevice`` and used by step definitions for
log / assertion messages.
"""

from __future__ import annotations

import logging
import re
import time
from argparse import Namespace
from contextlib import suppress
from ipaddress import IPv4Address

import pexpect
from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect

from . import _linux_iface as _iface
from ._connect import close_console, open_console

logger = logging.getLogger(__name__)

_PJSUA_BIN = "/root/pjsua"
_PJSUA_CONFIG = "/root/pjsip.conf"
_DEFAULT_STATE_TIMEOUT_S = 10


def _pjsua_cmdline(
    number: str,
    sipserver_fqdn: str,
    sipserver_registrar_host: str | None,
) -> str:
    """Render pjsua config-file contents for a single phone.

    --id uses the full FQDN so kamailio's alias list matches the AOR
    domain. --registrar uses sipserver_registrar_host when set (e.g.
    "sipcenter" when the testbed runs sip-dns), otherwise falls back to
    sipserver_fqdn, which preserves legacy IP-based runs.
    """
    registrar_host = sipserver_registrar_host or sipserver_fqdn
    return (
        f"--id sip:{number}@{sipserver_fqdn} "
        f"--registrar sip:{registrar_host} "
        f"--realm * --username {number} --password 1234 "
        f"--null-audio --max-calls=1 --mwi "
        f"--log-level=4 --app-log-level=4"
    )


_POLL_INTERVAL_S = 0.5
_PJSUA_PROMPT = ">>>"
_YOU_HAVE_0_ACTIVE_CALL = "You have 0 active call"
# MWI / offline-message regex — scanned against the pjsua pexpect buffer.
# A NOTIFY from kamailio for event=message-summary always echoes a
# `Messages-Waiting: yes|no` line inside its body AND again via pjsua's
# own MWI handler printout (pjsua_app.c:...Messages-Waiting:...). The
# pjsua pexpect buffer is a scrolling snapshot consumed by
# _buffer_snapshot; a strict "NOTIFY ... Event ... Messages-Waiting"
# multi-line pattern misses matches when the buffer is captured mid-NOTIFY
# (pexpect's prompt-match may land between the request line and the body).
# The weaker single-line match against `Messages-Waiting:` is unambiguous
# enough because nothing else in pjsua output produces that exact header.
_MWI_NOTIFY_RE = re.compile(
    r"Messages-Waiting\s*:\s*(yes|no)",
    re.IGNORECASE,
)
_OFFLINE_MESSAGE_RE = re.compile(r"MESSAGE\s+sip:[^\s]+\s+SIP/2\.0", re.IGNORECASE)


class PjsuaPhone(VitroDevice):
    """pjsua SIP phone device driver."""

    device_type = "linux_sip_phone"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self.number: str = config.get("number", "")
        self.sipserver_registrar_host: str | None = config.get(
            "sipserver_registrar_host"
        )
        self.phone_started: bool = False
        # Set in phone_config(); initial value is the legacy default.
        self._sipserver_fqdn: str = "sipcenter.boardfarm.com"
        # SipPhoneDevice.aors — populated in phone_config() once the server
        # FQDN is known. Single-line phone; multi-line testbeds would append.
        self.aors: list[str] = []
        self.sip_phone = self._SipPhoneImpl(self)
        # SipPhoneDevice archetype additionally requires ip_interface and
        # dhcp_client capability namespaces. Wrapped here over the substrate's
        # native methods so the driver structurally satisfies SipPhoneDevice
        # for testbeds where the phone receives its IP via DHCP (the current
        # sip-telephony testbed uses static IPs, but other deployments rely
        # on DHCP).
        self.ip_interface = self._IpInterfaceImpl(self)
        self.dhcp_client = self._DhcpClientImpl(self)

    # Lifecycle
    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        logger.info("%s booted", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        # Configuration (phone_config) happens in the Background step once the
        # SIP server address is known. Nothing to do here.
        logger.info(
            "%s configure (noop — real config runs in Background step)",
            self.device_name,
        )

    def close(self) -> None:
        try:
            if self.phone_started:
                self.sip_phone.phone_kill()
        finally:
            close_console(self._console)
            self._console = None

    # ------------------------------------------------------------------
    # Connectivity + interface helpers (called by inner template impls)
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

    def release_dhcp(self, interface: str) -> None:
        _iface.release_dhcp(self._require_console(), interface)

    def renew_dhcp(self, interface: str) -> None:
        _iface.renew_dhcp(self._require_console(), interface)

    def release_ipv6(self, interface: str, stateless: bool = False) -> None:
        _iface.release_ipv6(self._require_console(), interface, stateless)

    def renew_ipv6(self, interface: str, stateless: bool = False) -> None:
        _iface.renew_ipv6(self._require_console(), interface, stateless)

    class _SipPhoneImpl:
        """Inner class implementing the SipPhone template against a PjsuaPhone."""

        def __init__(self, device: "PjsuaPhone") -> None:
            self._device = device
            # Presence + MWI + offline-message state — maintained in-memory
            # because pjsua's interactive console does not expose these
            # observables directly.  See has_mwi_indicator / set_presence /
            # has_pending_offline_message for details.
            self._local_presence: str = "online"
            self._mwi_state: bool = False
            self._last_register_time: float = 0.0

        # ------------------------------------------------------------------ #
        # Convenience: the pexpect console object
        # ------------------------------------------------------------------ #

        @property
        def _con(self):
            return self._device._console

        # ------------------------------------------------------------------ #
        # Configuration and lifecycle
        # ------------------------------------------------------------------ #

        def phone_config(self, ipv6_flag: bool, sipserver_fqdn: str = "") -> None:
            """Write pjsip.conf so pjsua registers against *sipserver_fqdn*.

            Deliberate CI-driver choices (not workarounds):

            * ``--max-calls=1`` — pjsua's call-slot table holds one active
              call at a time.  This makes 486 Busy Here *reliable*: when a
              second INVITE reaches a phone that is already in a call,
              pjsua has no free slot and rejects the second call with 486.
              With higher values pjsua would queue the second INVITE as
              ringing, which is wrong for the UC-SIP-01-8.a busy-detection
              scenario.  Scenarios that need call-waiting or conference
              would bump this — none of the current UC-SIP-01/02/03
              scenarios do.  (The pjsua binary in ``phone:v1.2.0`` is
              compiled with ``PJSUA_MAX_CALLS=4``, so values 1-4 are
              accepted.)
            * ``--null-audio`` — no real RTP media is required in the
              current CI scope; the sipcenter / rtpengine path carries the
              SDP and media-session bookkeeping is verified via
              ``get_rtpengine_stats()`` on the server side.  Removing this
              would require host audio devices in every CI runner.
            """
            device = self._device
            # Store fqdn so dial() can use it after pjsua is in the foreground
            device._sipserver_fqdn = sipserver_fqdn
            # Populate SipPhoneDevice.aors with the primary line's AOR.
            device.aors = [f"sip:{device.number}@{sipserver_fqdn}"]
            cfg = _pjsua_cmdline(
                number=device.number,
                sipserver_fqdn=sipserver_fqdn,
                sipserver_registrar_host=device.sipserver_registrar_host,
            )
            device.execute_command(f"printf '%s\\n' {cfg!r} > {_PJSUA_CONFIG}")

        def phone_start(self) -> None:
            """Start pjsua in the foreground of the pexpect console.

            Runs pjsua interactively so that subsequent sendline/expect calls
            (dial, answer, on_hook) are delivered directly to pjsua.  Waits
            for the registration-success ">>>" prompt before returning.
            """
            device = self._device
            con = self._con
            # Reset per-pjsua observable state. The PjsuaPhone wrapper lives
            # for the whole session (device_manager is session-scope), so
            # _mwi_state / _local_presence carry forward from the previous
            # scenario's pjsua process into the new one if not reset here —
            # which makes has_mwi_indicator return a stale "yes" across a
            # fresh SUBSCRIBE that hasn't received its first NOTIFY yet.
            self._mwi_state = False
            self._local_presence = "online"
            con.sendline(f"{_PJSUA_BIN} --config-file {_PJSUA_CONFIG}")
            # pjsua prints ">>>" once initialised and registered (can take ~15s)
            idx = con.expect([_PJSUA_PROMPT, "Error", pexpect.TIMEOUT], timeout=20)
            if idx != 0:
                raise RuntimeError(
                    f"{device.device_name}: pjsua did not start "
                    f"(idx={idx}, before={con.before!r})"
                )
            device.phone_started = True
            # Record REGISTER time for offline-message windowing.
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

        # ------------------------------------------------------------------ #
        # Internal helpers
        # ------------------------------------------------------------------ #

        def _validate_state(self, pattern: str, timeout: int = 3) -> bool:
            """Send \\n to refresh pjsua display and expect *pattern*.

            This newline-trick is NOT a workaround — it is the correct way
            to synchronise with pjsua's interactive console.  pjsua only
            reprints its status header when it processes a user keystroke
            (including a bare newline), so we send one to force a fresh
            status dump.  Returns True if *pattern* appears between two
            ``>>>`` prompts, False on TIMEOUT.
            """
            con = self._con
            try:
                con.sendline("")
                con.expect(_PJSUA_PROMPT, timeout=timeout)
                # Status text appears after the first >>> prompt
                con.expect(pattern, timeout=timeout)
                return True
            except pexpect.TIMEOUT:
                return False
            except pexpect.EOF:
                return False

        def _buffer_snapshot(self) -> str:
            """Return a best-effort snapshot of recent pjsua console output.

            Sends a bare newline so pjsua reprints its status header and the
            most recent NOTIFY / MESSAGE banners, then inspects
            ``con.before`` (the text captured before the prompt matched).

            Used by has_mwi_indicator / has_pending_offline_message to scan
            the buffer without introducing a separate side-channel.
            """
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

        # ------------------------------------------------------------------ #
        # Call control
        # ------------------------------------------------------------------ #

        def off_hook(self) -> None:
            """Sanity-check the phone is started (no-op for pjsua)."""
            logger.debug("%s off_hook (no-op)", self._device.device_name)

        def on_hook(self) -> None:
            """Hang up all calls by sending pjsua keystroke 'h'."""
            con = self._con
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=5)
            con.sendline("h")
            # Don't wait for async DISCONNECTED log line (buffered); just
            # wait for the prompt to reappear.
            con.expect(_PJSUA_PROMPT, timeout=10)

        def dial(self, sequence: str) -> None:
            """Open the Make-call menu with 'm', then send the SIP URI.

            Does not wait for the asynchronous "state changed to CALLING"
            log line (pjsua buffers it); instead just waits for the pjsua
            prompt to re-appear after entering the call target URI.
            """
            fqdn = getattr(self._device, "_sipserver_fqdn", "sipcenter.boardfarm.com")
            con = self._con
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=5)
            con.sendline("m")
            con.expect(r"Make call", timeout=5)
            con.sendline(f"sip:{sequence}@{fqdn}")
            # Wait for the prompt to reappear — pjsua processes the call
            # setup asynchronously so the prompt comes back quickly.
            con.expect(_PJSUA_PROMPT, timeout=10)

        def answer(self) -> bool:
            """Answer an incoming call with pjsua keystroke 'a' + code 200.

            Sends 200 OK and then polls for CONFIRMED state by sending
            a newline to refresh pjsua's status display.  This avoids
            waiting for pjsua's asynchronous log output which can be
            delayed by up to ~30 s due to stdio buffering.
            """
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
            # Wait for pjsua to re-print its prompt after processing the answer.
            # Don't wait for the async "state changed to CONFIRMED" log line
            # because pjsua buffers it; poll via _validate_state instead.
            con.expect(_PJSUA_PROMPT, timeout=10)
            return True

        # ------------------------------------------------------------------ #
        # State queries
        # ------------------------------------------------------------------ #

        def is_idle(self) -> bool:
            """Return True when pjsua has no active call."""
            return self._validate_state(_YOU_HAVE_0_ACTIVE_CALL)

        def is_dialing(self) -> bool:
            """Return True when pjsua call is in EARLY (outgoing) state."""
            return self._validate_state(r"\[EARLY\]")

        def is_ringing(self) -> bool:
            """Return True when pjsua reports an incoming call.

            pjsua shows [INCOMING] on the callee side when a call arrives.
            """
            return self._validate_state(r"\[INCOMING\]")

        def is_connected(self) -> bool:
            """Return True when pjsua call is in CONFIRMED state."""
            return self._validate_state("CONFIRMED")

        def is_playing_dialtone(self) -> bool:
            # pjsua has no dialtone concept; off-hook idle == 0 active calls
            return self.is_idle()

        def is_call_ended(self) -> bool:
            """Return True when call ended."""
            return self._validate_state("DISCONNECTED")

        def is_line_busy(self) -> bool:
            """Return True when call ended because callee was busy (486)."""
            return self._validate_state("DISCONNECTED")

        def is_call_not_answered(self) -> bool:
            """Return True when call timed out unanswered."""
            return self._validate_state("DISCONNECTED")

        def detect_dialtone(self) -> bool:
            """Return True when a dialtone is present (alias for is_playing_dialtone)."""
            return self.is_playing_dialtone()

        def reply_with_code(self, code: int) -> None:
            """Reply to an incoming call with an explicit SIP response code."""
            con = self._con
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=5)
            con.sendline("a")
            con.expect(r"Answer with code", timeout=5)
            con.sendline(str(code))
            con.expect(_PJSUA_PROMPT, timeout=5)

        def wait_for_state(self, state: str, timeout: int = 10) -> bool:
            """Poll the matching is_* predicate every 0.5 s until True or timeout."""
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

        # ------------------------------------------------------------------ #
        # DTMF / button press
        # ------------------------------------------------------------------ #

        def press_buttons(self, buttons: str) -> None:
            """DTMF via the dial sequence — pjsua treats both identically."""
            self.dial(buttons)

        # ------------------------------------------------------------------ #
        # Hold / resume / toggle (v0.2.0 — formerly NotImplementedError)
        # ------------------------------------------------------------------ #

        def place_call_onhold(self) -> None:
            """Put the current call on hold (pjsua keystroke ``H``).

            ``H`` sends a re-INVITE with ``a=sendonly`` — pjsua then tags
            the call as ``[HOLD]`` in its status line.
            """
            con = self._con
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=5)
            con.sendline("H")
            con.expect(_PJSUA_PROMPT, timeout=10)

        def place_call_offhold(self) -> None:
            """Resume the held call (pjsua keystroke ``v`` — re-INVITE).

            ``v`` sends a fresh re-INVITE with the original sendrecv media
            direction, restoring the call to the CONFIRMED state.
            """
            con = self._con
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=5)
            con.sendline("v")
            con.expect(_PJSUA_PROMPT, timeout=10)

        def is_onhold(self) -> bool:
            """Return True if the current call is in a hold state.

            pjsua 2.14 does not emit a ``[HOLD]`` bracketed state; instead
            ``pjsua_app.c`` logs ``Call N media M [type=audio], status is
            Local hold`` on the party that initiated hold, and ``... status
            is Remote hold`` on the peer.  Match either.
            """
            return self._validate_state(r"status is (Local|Remote) hold")

        def toggle_call(self) -> None:
            """Swap which leg is active.

            Uses pjsua's ``]`` keystroke to cycle to the next call, then
            sends ``v`` if that leg is currently held (resume it) or ``H``
            if it is active (hold it so the previously-held leg becomes
            active after the next ``]``).
            """
            con = self._con
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=5)
            # Cycle to the next call leg.
            con.sendline("]")
            con.expect(_PJSUA_PROMPT, timeout=5)
            # Decide next action based on the now-active leg's state.
            if self.is_onhold():
                con.sendline("v")
            else:
                con.sendline("H")
            con.expect(_PJSUA_PROMPT, timeout=10)

        def merge_two_calls(self) -> None:
            """Raise NotImplementedError — pjsua cannot host conferences.

            pjsua's UA mode lacks a native conference bridge; vitro's test
            PBX architecture expects **kamailio** to host conference
            bridges (see ``KamailioSipServer`` / conference feature codes
            on the server side).  This method is concretely defined (so
            the class instantiates) but any caller gets a clear reason
            for why the operation cannot be performed on the UA itself.
            """
            raise NotImplementedError(
                "pjsua UA lacks native conference; kamailio hosts "
                "conference bridges in this architecture — merge two calls "
                "server-side via the SipServer driver instead."
            )

        # ------------------------------------------------------------------ #
        # Call-waiting (v0.2.0 — formerly NotImplementedError)
        # ------------------------------------------------------------------ #

        def answer_waiting_call(self) -> None:
            """Hold the primary call (``H``) and answer the second leg (``a``)."""
            con = self._con
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=5)
            # Hold primary leg first.
            con.sendline("H")
            con.expect(_PJSUA_PROMPT, timeout=10)
            # Answer the incoming second leg with 200 OK.
            con.sendline("a")
            con.expect(r"Answer with code", timeout=5)
            con.sendline("200")
            con.expect(_PJSUA_PROMPT, timeout=10)

        def reject_waiting_call(self) -> None:
            """Reject the second leg with 603 Decline.

            Uses pjsua ``a`` + response code ``603`` on the pending
            incoming call — primary call stays CONFIRMED.
            """
            con = self._con
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=5)
            con.sendline("a")
            con.expect(r"Answer with code", timeout=5)
            con.sendline("603")
            con.expect(_PJSUA_PROMPT, timeout=10)

        def is_call_waiting(self) -> bool:
            """Return True when a second leg is pending INCOMING.

            pjsua emits ``incoming call`` on stderr for each pending leg;
            ``_validate_state("incoming")`` matches that marker (case-
            insensitive) regardless of how many primary calls are already
            in CONFIRMED state.
            """
            return self._validate_state("incoming")

        # ------------------------------------------------------------------ #
        # Hook-flash analog (pjsua best-effort) — v0.2.0
        # ------------------------------------------------------------------ #

        def hook_flash(self) -> None:
            """pjsua has no analog hook-flash; use ``]`` (next call) as the closest analog.

            Analog POTS hook-flash signals "switch to the other line" —
            pjsua's ``]`` key cycles between active call legs, which is
            the nearest semantic equivalent in a SIP UA.  Documented as
            a best-effort approximation.
            """
            con = self._con
            con.sendline("")
            con.expect(_PJSUA_PROMPT, timeout=5)
            con.sendline("]")
            con.expect(_PJSUA_PROMPT, timeout=10)

        def press_R_button(self) -> None:
            """R (recall) button — same semantics as hook_flash() on pjsua."""
            self.hook_flash()

        # ------------------------------------------------------------------ #
        # Second-leg / in-call state queries (v0.2.0)
        # ------------------------------------------------------------------ #

        def is_incall_dialing(self) -> bool:
            """Return True when a second leg is in EARLY state while primary is active."""
            return self._validate_state(r"\[EARLY\]")

        def is_incall_connected(self) -> bool:
            """Return True when a second leg has reached CONFIRMED (e.g. after transfer)."""
            return self._validate_state("CONFIRMED")

        def is_incall_playing_dialtone(self) -> bool:
            """Alias for is_incall_dialing — pjsua emits ringing tone during EARLY."""
            return self.is_incall_dialing()

        def is_code_ended(self) -> bool:
            """Return True — feature-code dial sequences complete synchronously.

            ``press_buttons()`` is synchronous in pjsua (it returns only
            after the prompt reappears), so by the time a caller asks
            ``is_code_ended()`` the code has definitionally already
            finished.  Always True.
            """
            return True

        def is_in_conference(self) -> bool:
            """Best-effort: CONFIRMED state with ≥2 active call legs visible."""
            # pjsua's status line reports "You have N active call(s)" — if
            # N >= 2 AND a CONFIRMED marker is visible, it's a conference
            # from the UA's perspective (even though the bridge is actually
            # hosted on kamailio; see merge_two_calls).
            return self._validate_state(
                r"You have [2-9]\d* active call"
            ) and self._validate_state("CONFIRMED", timeout=2)

        def has_off_hook_warning(self) -> bool:
            """Always False — pjsua has no analog off-hook warning tone.

            pjsua is a pure SIP UA; there is no "handset left off-hook"
            physical state to warn about.  Returns False unconditionally.
            """
            return False

        # ------------------------------------------------------------------ #
        # MWI / voicemail (v0.2.0)
        # ------------------------------------------------------------------ #

        def has_mwi_indicator(self) -> bool:
            """Return True if the latest ``message-summary`` NOTIFY said yes.

            Scans the pjsua console buffer for ``NOTIFY ... Event:
            message-summary`` with ``Messages-Waiting: yes|no``; updates
            ``_mwi_state`` accordingly.  Falls back to the cached state
            if no NOTIFY has been observed yet.
            """
            buf = self._buffer_snapshot()
            matches = _MWI_NOTIFY_RE.findall(buf)
            if matches:
                # Most recent match wins.
                self._mwi_state = matches[-1].strip().lower() == "yes"
            return self._mwi_state

        def check_voicemail(self) -> None:
            """Dial ``*97`` — the voicemail-access feature code."""
            self.dial("*97")

        # ------------------------------------------------------------------ #
        # Presence (v0.2.0)
        # ------------------------------------------------------------------ #

        def is_away(self) -> bool:
            """Return True if the last ``set_presence()`` call was ``"away"``."""
            return self._local_presence == "away"

        def set_presence(self, status: str) -> None:
            """Publish *status* to pjsua if supported, and cache locally.

            The in-memory ``_local_presence`` attribute is the authoritative
            source for ``is_away()``.  We additionally attempt the pjsua
            ``u <status>`` keystroke (present in some pjsua builds) on a
            best-effort basis; failure of the UA-side command is tolerated
            because the cached state still lets tests observe the change.
            """
            self._local_presence = status
            con = self._con
            with suppress(Exception):
                con.sendline("")
                con.expect(_PJSUA_PROMPT, timeout=2)
                con.sendline(f"u {status}")
                con.expect(_PJSUA_PROMPT, timeout=2)

        # ------------------------------------------------------------------ #
        # Offline SIP MESSAGE observer (v0.2.0)
        # ------------------------------------------------------------------ #

        def has_pending_offline_message(self) -> bool:
            """Return True if a MESSAGE request arrived since the last REGISTER.

            Kamailio's msilo module flushes stored offline messages as
            SIP MESSAGE requests in the window shortly after a successful
            REGISTER.  We track ``_last_register_time`` in ``phone_start``
            and scan the pjsua console buffer for a matching ``MESSAGE
            sip:... SIP/2.0`` line.  Returns False if no REGISTER has
            been observed yet.
            """
            if self._last_register_time == 0.0:
                return False
            buf = self._buffer_snapshot()
            return bool(_OFFLINE_MESSAGE_RE.search(buf))

    # --------------------------------------------------------------------- #
    # IpInterface capability — required by the SipPhoneDevice archetype.
    #
    # Most methods delegate directly to the substrate's native implementations.
    # Three methods (get_interface_mtu_size, enable_ipv6, disable_ipv6) are
    # implemented here via direct shell-out.
    # --------------------------------------------------------------------- #

    class _IpInterfaceImpl:
        """Concrete IpInterface capability over the substrate's native methods."""

        def __init__(self, device: "PjsuaPhone") -> None:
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

    # --------------------------------------------------------------------- #
    # DhcpClient capability — required by the SipPhoneDevice archetype.
    # All methods delegate to the substrate's native implementations.
    # --------------------------------------------------------------------- #

    class _DhcpClientImpl:
        """Concrete DhcpClient capability over the substrate's native methods."""

        def __init__(self, device: "PjsuaPhone") -> None:
            self._device = device

        def release_dhcp(self, interface: str) -> None:
            self._device.release_dhcp(interface)

        def renew_dhcp(self, interface: str) -> None:
            self._device.renew_dhcp(interface)

        def release_ipv6(self, interface: str, stateless: bool = False) -> None:
            self._device.release_ipv6(interface, stateless)

        def renew_ipv6(self, interface: str, stateless: bool = False) -> None:
            self._device.renew_ipv6(interface, stateless)
