from argparse import Namespace
from unittest.mock import MagicMock, patch

import pytest

from sip_plugin.devices.pjsua_phone import PjsuaPhone
from sip_plugin.devices.impls.pjsua_sip import _pjsua_cmdline


@pytest.fixture
def device_config():
    return {
        "name": "phone1",
        "type": "linux_sip_phone",
        "connection_type": "local_cmd",
        "conn_cmd": ["docker exec -i phone1 bash -i"],
        "number": "1000",
    }


@pytest.fixture
def cmdline_args():
    return Namespace()


def _make_mock_console():
    """Return a MagicMock that behaves like a pexpect console.

    ``expect`` returns 0 by default (i.e. the first pattern matched), which
    corresponds to successful prompt matching throughout the driver code.
    """
    con = MagicMock()
    con.expect.return_value = 0
    con._shell_prompt = r"\$"
    con.before = ""
    return con


def _make_phone(device_config, cmdline_args):
    """Construct a PjsuaPhone with a mocked console and its _connect patched."""
    with patch("sip_plugin.devices.pjsua_phone.open_console"):
        phone = PjsuaPhone(device_config, cmdline_args)
    con = _make_mock_console()
    phone._console = con
    return phone, con


def test_device_type_registration(device_config, cmdline_args):
    with patch("sip_plugin.devices.pjsua_phone.open_console"):
        phone = PjsuaPhone(device_config, cmdline_args)
    assert phone.device_type == "linux_sip_phone"
    assert phone.sip_phone.number == "1000"
    assert phone.phone_started is False
    assert isinstance(phone.sip_phone, object)


def test_phone_start_sets_flag_and_invokes_pjsua(device_config, cmdline_args):
    """phone_start() sends the pjsua launch command and sets phone_started."""
    phone, con = _make_phone(device_config, cmdline_args)
    phone.sip_phone.phone_start()
    # pjsua binary path must appear in the sendline call
    sent_lines = [call.args[0] for call in con.sendline.call_args_list]
    assert any("/root/pjsua" in line for line in sent_lines), (
        f"Expected pjsua launch in sendline calls; got {sent_lines}"
    )
    assert phone.phone_started is True


def test_phone_kill_clears_flag(device_config, cmdline_args):
    """phone_kill() sends 'q' and resets phone_started to False."""
    phone, con = _make_phone(device_config, cmdline_args)
    # Simulate a started phone
    phone.sip_phone.phone_start()
    assert phone.phone_started is True
    phone.sip_phone.phone_kill()
    sent_lines = [call.args[0] for call in con.sendline.call_args_list]
    assert "q" in sent_lines, f"Expected 'q' in sendline calls; got {sent_lines}"
    assert phone.phone_started is False


def test_dial_sends_m_then_number(device_config, cmdline_args):
    """dial('2000') opens the Make-call menu with 'm', then sends the SIP URI."""
    phone, con = _make_phone(device_config, cmdline_args)
    phone._sipserver_fqdn = "sipcenter.boardfarm.com"
    phone.sip_phone.dial("2000")
    sent = [call.args[0] for call in con.sendline.call_args_list]
    # Sequence: "" (flush), "m", "sip:2000@sipcenter.boardfarm.com"
    assert "m" in sent, f"Expected 'm' in sendline calls; got {sent}"
    assert "sip:2000@sipcenter.boardfarm.com" in sent, (
        f"Expected SIP URI in sendline calls; got {sent}"
    )
    m_idx = sent.index("m")
    uri_idx = sent.index("sip:2000@sipcenter.boardfarm.com")
    assert m_idx < uri_idx, "'m' must be sent before the SIP URI"


def test_answer_sends_a(device_config, cmdline_args):
    """answer() sends 'a' to accept the incoming call and returns True."""
    phone, con = _make_phone(device_config, cmdline_args)
    ok = phone.sip_phone.answer()
    assert ok is True
    sent = [call.args[0] for call in con.sendline.call_args_list]
    assert "a" in sent, f"Expected 'a' in sendline calls; got {sent}"


def test_on_hook_sends_h(device_config, cmdline_args):
    """on_hook() sends 'h' to hang up all active calls."""
    phone, con = _make_phone(device_config, cmdline_args)
    phone.sip_phone.on_hook()
    sent = [call.args[0] for call in con.sendline.call_args_list]
    assert "h" in sent, f"Expected 'h' in sendline calls; got {sent}"


def test_is_ringing_true_when_incoming_call_prompt(device_config, cmdline_args):
    """is_ringing() returns True when pjsua shows [INCOMING] in its status."""
    phone, con = _make_phone(device_config, cmdline_args)
    assert phone.sip_phone.is_ringing() is True


def test_is_connected_true_when_confirmed_prompt(device_config, cmdline_args):
    """is_connected() returns True when pjsua shows CONFIRMED in its status."""
    phone, con = _make_phone(device_config, cmdline_args)
    assert phone.sip_phone.is_connected() is True


def test_wait_for_state_polls_until_condition(device_config, cmdline_args):
    """wait_for_state('ringing') returns True once is_ringing() succeeds.

    Arrange the mock so the first _validate_state call times out (simulating
    the phone not yet ringing) and the second succeeds.
    """
    import pexpect as _pexpect

    phone, con = _make_phone(device_config, cmdline_args)
    # First poll: expect raises TIMEOUT (not ringing yet)
    # Second poll: expect returns 0 (ringing)
    con.expect.side_effect = [
        0,  # flush prompt on first _validate_state call
        _pexpect.TIMEOUT(None),  # pattern not found → is_ringing() == False
        0,  # flush prompt on second _validate_state call
        0,  # pattern found → is_ringing() == True
    ]
    assert phone.sip_phone.wait_for_state("ringing", timeout=5) is True


def test_press_buttons_delegates_to_dial(device_config, cmdline_args):
    with patch("sip_plugin.devices.pjsua_phone.open_console"):
        phone = PjsuaPhone(device_config, cmdline_args)
    phone.sip_phone.dial = MagicMock()
    phone.sip_phone.press_buttons("1234")
    phone.sip_phone.dial.assert_called_with("1234")


# ---------------------------------------------------------------------------
# B.5 — tests for the newly-implemented methods
# ---------------------------------------------------------------------------


def test_place_call_onhold_sends_H_key(device_config, cmdline_args):
    """place_call_onhold() sends the pjsua 'H' keystroke."""
    phone, con = _make_phone(device_config, cmdline_args)
    phone.sip_phone.place_call_onhold()
    sent = [call.args[0] for call in con.sendline.call_args_list]
    assert "H" in sent, f"Expected 'H' in sendline calls; got {sent}"


def test_place_call_offhold_sends_v_key(device_config, cmdline_args):
    """place_call_offhold() sends the pjsua 'v' keystroke (re-INVITE)."""
    phone, con = _make_phone(device_config, cmdline_args)
    phone.sip_phone.place_call_offhold()
    sent = [call.args[0] for call in con.sendline.call_args_list]
    assert "v" in sent, f"Expected 'v' in sendline calls; got {sent}"


def test_is_onhold_validates_media_status_hold(device_config, cmdline_args):
    """is_onhold() returns True when pjsua logs ``status is Local/Remote hold``."""
    phone, con = _make_phone(device_config, cmdline_args)
    # _validate_state sends "" then expects _PJSUA_PROMPT then pattern; both
    # return 0 (match found) for the hold case.
    assert phone.sip_phone.is_onhold() is True
    # _validate_state was called with a pattern that matches pjsua's actual
    # hold output — "status is Local hold" or "status is Remote hold".
    last_expect_args = [call.args[0] for call in con.expect.call_args_list]
    assert any(
        "Local" in str(a) and "Remote" in str(a) and "hold" in str(a)
        for a in last_expect_args
    ), f"Expected pjsua-format hold pattern passed to expect(); got {last_expect_args}"


def test_toggle_call_swaps_legs(device_config, cmdline_args):
    """toggle_call() sends ']' to cycle then H or v based on state."""
    phone, con = _make_phone(device_config, cmdline_args)
    # Default mock returns 0 from expect, so the HOLD check inside toggle_call
    # will match → we expect 'v' to be sent to resume.
    phone.sip_phone.toggle_call()
    sent = [call.args[0] for call in con.sendline.call_args_list]
    assert "]" in sent, f"Expected ']' (next call) in sendline calls; got {sent}"
    # Either 'v' (resume held leg) or 'H' (hold active leg) must be sent
    # — but exactly one of them, after the ']'.
    assert ("v" in sent) or ("H" in sent), (
        f"Expected 'v' or 'H' in sendline calls; got {sent}"
    )
    bracket_idx = sent.index("]")
    hv_idx = sent.index("v") if "v" in sent else sent.index("H")
    assert bracket_idx < hv_idx, "']' must be sent before the follow-up hold/resume key"


def test_has_mwi_indicator_parses_message_summary_notify(device_config, cmdline_args):
    """has_mwi_indicator() parses a NOTIFY message-summary 'yes' from the buffer."""
    phone, con = _make_phone(device_config, cmdline_args)
    # Simulate a pjsua console buffer containing a MWI NOTIFY.
    con.before = (
        "Some log noise\r\n"
        "NOTIFY sip:1000@sipcenter.boardfarm.com SIP/2.0\r\n"
        "Event: message-summary\r\n"
        "Content-Type: application/simple-message-summary\r\n"
        "Messages-Waiting: yes\r\n"
        "Voice-Message: 1/0 (0/0)\r\n"
        ">>>\r\n"
    )
    assert phone.sip_phone.has_mwi_indicator() is True
    # Subsequent call sees a 'no' NOTIFY and flips the state.
    con.before = (
        "NOTIFY sip:1000@sipcenter.boardfarm.com SIP/2.0\r\n"
        "Event: message-summary\r\n"
        "Messages-Waiting: no\r\n"
    )
    assert phone.sip_phone.has_mwi_indicator() is False


def test_check_voicemail_dials_star_97(device_config, cmdline_args):
    """check_voicemail() delegates to dial('*97')."""
    phone, _con = _make_phone(device_config, cmdline_args)
    phone.sip_phone.dial = MagicMock()
    phone.sip_phone.check_voicemail()
    phone.sip_phone.dial.assert_called_once_with("*97")


def test_set_presence_caches_local_state(device_config, cmdline_args):
    """set_presence() stores the status in _local_presence; is_away() reflects it."""
    phone, _con = _make_phone(device_config, cmdline_args)
    phone.sip_phone.set_presence("away")
    assert phone.sip_phone._local_presence == "away"
    assert phone.sip_phone.is_away() is True
    phone.sip_phone.set_presence("online")
    assert phone.sip_phone.is_away() is False


def test_max_calls_is_one_in_phone_config(device_config, cmdline_args):
    """phone_config() writes --max-calls=1 into pjsip.conf so pjsua rejects
    a second INVITE with 486 Busy Here (reliable busy-detection)."""
    phone, _con = _make_phone(device_config, cmdline_args)
    phone.execute_command = MagicMock()
    phone.sip_phone.phone_config(ipv6_flag=False, sipserver_fqdn="sipcenter.example")
    phone.execute_command.assert_called_once()
    written_cmd = phone.execute_command.call_args.args[0]
    assert "--max-calls=1" in written_cmd, (
        f"Expected --max-calls=1 in config write; got {written_cmd}"
    )
    # Higher values let pjsua accept a second concurrent INVITE, defeating
    # reliable 486 Busy rejection.
    for wrong in ("--max-calls=4", "--max-calls=8"):
        assert wrong not in written_cmd, (
            f"{wrong} must not appear in config; got {written_cmd}"
        )
    # Keep --null-audio for CI-friendly operation.
    assert "--null-audio" in written_cmd


def test_merge_two_calls_raises_with_documented_reason(device_config, cmdline_args):
    """merge_two_calls() raises NotImplementedError explaining the architecture."""
    phone, _con = _make_phone(device_config, cmdline_args)
    with pytest.raises(NotImplementedError, match=r"pjsua UA lacks native conference"):
        phone.sip_phone.merge_two_calls()


def test_reject_waiting_call_sends_603(device_config, cmdline_args):
    """reject_waiting_call() sends 'a' then '603' to decline the second leg."""
    phone, con = _make_phone(device_config, cmdline_args)
    phone.sip_phone.reject_waiting_call()
    sent = [call.args[0] for call in con.sendline.call_args_list]
    assert "a" in sent, f"Expected 'a' in sendline calls; got {sent}"
    assert "603" in sent, f"Expected '603' response code; got {sent}"
    a_idx = sent.index("a")
    code_idx = sent.index("603")
    assert a_idx < code_idx, "'a' must precede '603'"


def test_has_off_hook_warning_always_false(device_config, cmdline_args):
    """has_off_hook_warning() returns False unconditionally on pjsua."""
    phone, _con = _make_phone(device_config, cmdline_args)
    assert phone.sip_phone.has_off_hook_warning() is False


def test_is_code_ended_always_true(device_config, cmdline_args):
    """is_code_ended() returns True — press_buttons completes synchronously."""
    phone, _con = _make_phone(device_config, cmdline_args)
    assert phone.sip_phone.is_code_ended() is True


# ---------------------------------------------------------------------------
# Task 5 — sipserver_registrar_host knob
# ---------------------------------------------------------------------------


def test_registrar_host_defaults_to_fqdn_when_alias_absent():
    """When sipserver_registrar_host is not configured, --registrar
    uses sipserver_fqdn (preserving legacy IP-based runs)."""
    cfg = _pjsua_cmdline(
        number="1000",
        sipserver_fqdn="172.25.1.5",
        sipserver_registrar_host=None,
    )
    assert "--id sip:1000@172.25.1.5 " in cfg
    assert "--registrar sip:172.25.1.5 " in cfg


def test_registrar_host_uses_alias_when_configured():
    """When sipserver_registrar_host is set, --registrar uses that value
    while --id continues to use sipserver_fqdn for AOR compatibility."""
    cfg = _pjsua_cmdline(
        number="1000",
        sipserver_fqdn="sipcenter.vitro.com",
        sipserver_registrar_host="sipcenter",
    )
    assert "--id sip:1000@sipcenter.vitro.com " in cfg
    assert "--registrar sip:sipcenter " in cfg
