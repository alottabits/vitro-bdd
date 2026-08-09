"""Unit tests for the SIP telephony step definitions.

Each step is exercised for both assessment outcomes (statement true → step
passes; statement false → step raises). Yielding steps additionally have
teardown coverage. Devices are mocked with ``MagicMock``; the steps reach
into ``phone.sip_phone.<method>`` and ``sipcenter.sip_server.<method>``,
both of which are mock namespaces configured via the conftest fixtures.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from step_defs.sip_phone_steps import (
    _phone_dials_phone,
    _phone_hangup_by_name,
    _register_phones_for_scenario,
    assign_caller_callee_roles,
    at_least_two_phones_registered,
    both_phones_return_to_idle,
    both_phones_should_be_connected,
    both_phones_should_return_to_idle,
    callee_rejects_call,
    callee_sends_busy_response,
    caller_calls_callee,
    caller_plays_busy_tone,
    caller_plays_rejection_tone,
    caller_stops_ringing_indication,
    check_kamailio_active_calls,
    check_rtpengine_engagement,
    either_party_hangs_up_on_failure,
    ensure_phone_registered,
    get_phone_by_name,
    get_phone_by_role,
    parties_experience_no_audio,
    phone1_dials_phone2,
    phone1_hangs_up,
    phone_answers_call,
    phone_answers_incoming_call,
    phone_dials_callees_number,
    phone_dials_invalid_number,
    phone_does_not_answer,
    phone_does_not_answer_no_answer_timeout,
    phone_has_n_unheard_voicemail_message,
    phone_has_no_pending_voicemail,
    phone_has_voicemail_enabled,
    phone_hangs_up,
    phone_hears_voicemail_greeting,
    phone_in_active_call,
    phone_indicates_hold_media_inactive,
    phone_is_connected,
    phone_is_idle,
    phone_is_in_hold_state,
    phone_leaves_voicemail_message,
    phone_mailbox_has_n_unheard_message,
    phone_mwi_indicator_is_active,
    phone_mwi_indicator_is_inactive,
    phone_off_hook,
    phone_places_call_on_hold,
    phone_plays_busy_tone_or_error,
    phone_registered,
    phone_rejects_call,
    phone_resumes_held_call,
    phone_should_return_to_idle,
    phone_should_start_ringing,
    rtp_media_fails,
    rtp_media_session_established,
    sip_server_clears_voicemail,
    sip_server_has_exactly_n_active_dialog,
    sip_server_has_n_active_dialogs,
    sip_server_is_running,
    sip_server_is_running_short,
    sip_server_reroutes_to_voicemail,
    sip_server_sends_rejection,
    sip_server_sends_response,
    sip_server_sends_timeout,
    sip_server_should_terminate_call,
    sip_signaling_completes,
    validate_use_case_phone_requirements,
    verify_phone_state,
    verify_rtp_session,
    verify_sip_message_in_logs,
    voicemail_sidecar_running_and_registered,
    wait_for_phone_state,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run_step(step_fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Execute a step function. Advance generators to first ``yield``.

    Returns the generator (or ``None``) so callers can drive teardown.
    """
    result = step_fn(*args, **kwargs)
    if inspect.isgenerator(result):
        next(result)
        return result
    return result


def _drive_teardown(gen: Any) -> None:
    """Advance a generator past its single ``yield`` so teardown runs."""
    with pytest.raises(StopIteration):
        next(gen)


# ===========================================================================
# Helper functions
# ===========================================================================


class TestGetPhoneByName:
    def test_known_returns_phone(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        assert get_phone_by_name(context_with_phones, "phone1") is phone1

    def test_unknown_raises(self, vt_context: SimpleNamespace) -> None:
        with pytest.raises(ValueError, match="not found in context"):
            get_phone_by_name(vt_context, "phone99")


class TestGetPhoneByRole:
    def test_caller_returns_assigned(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        assert get_phone_by_role(context_with_phones, "caller") is phone1

    def test_callee_returns_assigned(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        assert get_phone_by_role(context_with_phones, "callee") is phone2

    def test_caller_unset_raises(self, vt_context: SimpleNamespace) -> None:
        with pytest.raises(ValueError, match="Caller phone not set"):
            get_phone_by_role(vt_context, "caller")

    def test_unknown_role_raises(self, context_with_phones: SimpleNamespace) -> None:
        with pytest.raises(ValueError, match="Unknown role"):
            get_phone_by_role(context_with_phones, "operator")


class TestEnsurePhoneRegistered:
    def test_pass_when_number_in_online_users(
        self, phone1: MagicMock, mock_sipcenter: MagicMock
    ) -> None:
        ensure_phone_registered(phone1, mock_sipcenter)

    def test_fail_when_not_registered(
        self, phone1: MagicMock, mock_sipcenter: MagicMock
    ) -> None:
        mock_sipcenter.sip_server.get_online_users.return_value = ["9999"]
        with pytest.raises(AssertionError, match="not registered"):
            ensure_phone_registered(phone1, mock_sipcenter)


class TestVerifyPhoneState:
    @pytest.mark.parametrize(
        "state, attr",
        [("idle", "is_idle"), ("ringing", "is_ringing"), ("connected", "is_connected")],
    )
    def test_pass_when_state_matches(
        self, phone1: MagicMock, state: str, attr: str
    ) -> None:
        # default mock returns is_idle=True; flip the others positively
        for a in ("is_idle", "is_ringing", "is_connected"):
            getattr(phone1.sip_phone, a).return_value = a == attr
        verify_phone_state(phone1, state)

    def test_fail_when_state_mismatches(self, phone1: MagicMock) -> None:
        phone1.sip_phone.is_connected.return_value = False
        with pytest.raises(AssertionError, match="not in connected state"):
            verify_phone_state(phone1, "connected")

    def test_unknown_state_raises(self, phone1: MagicMock) -> None:
        with pytest.raises(ValueError, match="Unknown state"):
            verify_phone_state(phone1, "spinning")


class TestWaitForPhoneState:
    def test_returns_true_when_state_reached(self, phone1: MagicMock) -> None:
        phone1.sip_phone.wait_for_state.return_value = True
        assert wait_for_phone_state(phone1, "connected", timeout=1) is True

    def test_returns_false_when_state_not_reached(self, phone1: MagicMock) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        assert wait_for_phone_state(phone1, "connected", timeout=1) is False


class TestCheckKamailioActiveCalls:
    def test_returns_count(self, mock_sipcenter: MagicMock) -> None:
        mock_sipcenter.sip_server.get_active_calls.return_value = 3
        assert check_kamailio_active_calls(mock_sipcenter) == 3


class TestVerifySipMessageInLogs:
    def test_pass_when_message_found(
        self, mock_sipcenter: MagicMock, vt_context: SimpleNamespace
    ) -> None:
        mock_sipcenter.sip_server.verify_sip_message.return_value = True
        assert verify_sip_message_in_logs(mock_sipcenter, "INVITE", vt_context) is True

    def test_fail_when_message_missing(
        self, mock_sipcenter: MagicMock, vt_context: SimpleNamespace
    ) -> None:
        mock_sipcenter.sip_server.verify_sip_message.return_value = False
        with pytest.raises(AssertionError, match="not found in sipcenter log"):
            verify_sip_message_in_logs(mock_sipcenter, "BYE", vt_context)


class TestVerifyRtpSession:
    def test_returns_true_when_udp_seen(self, phone1: MagicMock) -> None:
        phone1.before = "udp 0 0 0.0.0.0:4001 0.0.0.0:*"
        assert verify_rtp_session(phone1) is True

    def test_returns_true_in_null_audio_mode(self, phone1: MagicMock) -> None:
        # No UDP output → still returns True (null-audio mode is benign).
        phone1.before = ""
        assert verify_rtp_session(phone1) is True


class TestCheckRtpengineEngagement:
    def test_returns_true_when_engaged(self, mock_sipcenter: MagicMock) -> None:
        mock_sipcenter.sip_server.get_rtpengine_stats.return_value = {"engaged": True}
        assert check_rtpengine_engagement(mock_sipcenter) is True

    def test_returns_false_when_not_engaged(self, mock_sipcenter: MagicMock) -> None:
        mock_sipcenter.sip_server.get_rtpengine_stats.return_value = {"engaged": False}
        assert check_rtpengine_engagement(mock_sipcenter) is False


class TestRegisterPhonesForScenario:
    def test_pass_registers_all(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
        phone1: MagicMock,
        phone2: MagicMock,
        fast_time: None,
    ) -> None:
        device_manager.get_device_by_type.return_value = mock_sipcenter
        device_manager.get_devices_by_type.return_value = {
            "phone1": phone1,
            "phone2": phone2,
        }
        registered = _register_phones_for_scenario(
            device_manager, vt_context, ["phone1", "phone2"]
        )
        assert [n for n, _ in registered] == ["phone1", "phone2"]
        phone1.sip_phone.phone_config.assert_called_once()
        mock_sipcenter.sip_server.add_user.assert_any_call("1001", password="1234")

    def test_fail_phone_not_in_inventory(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
        phone1: MagicMock,
    ) -> None:
        device_manager.get_device_by_type.return_value = mock_sipcenter
        device_manager.get_devices_by_type.return_value = {"phone1": phone1}
        with pytest.raises(ValueError, match="not in the"):
            _register_phones_for_scenario(
                device_manager, vt_context, ["phone1", "phone99"]
            )

    def test_fail_when_registration_times_out(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
        phone1: MagicMock,
        fast_time: None,
    ) -> None:
        # Online users never includes phone1's number → registration polling fails.
        mock_sipcenter.sip_server.get_online_users.return_value = ["9999"]
        device_manager.get_device_by_type.return_value = mock_sipcenter
        device_manager.get_devices_by_type.return_value = {"phone1": phone1}
        with pytest.raises(AssertionError, match="did not register"):
            _register_phones_for_scenario(device_manager, vt_context, ["phone1"])


class TestPhoneDialsPhoneHelper:
    def test_dials_and_records_roles(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock, phone2: MagicMock
    ) -> None:
        _phone_dials_phone("phone1", "phone2", context_with_phones)
        phone1.sip_phone.dial.assert_called_once_with("1002")
        assert context_with_phones.caller is phone1
        assert context_with_phones.callee is phone2


class TestPhoneHangupByNameHelper:
    def test_calls_on_hook(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        _phone_hangup_by_name("phone1", context_with_phones)
        phone1.sip_phone.on_hook.assert_called_once()


# ===========================================================================
# Background / setup steps
# ===========================================================================


class TestSipServerIsRunning:
    def test_pass_when_running(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
    ) -> None:
        device_manager.get_device_by_type.return_value = mock_sipcenter
        sip_server_is_running(device_manager, vt_context)
        assert vt_context.sipcenter is mock_sipcenter

    def test_fail_when_not_running(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
    ) -> None:
        mock_sipcenter.sip_server.get_status.return_value = "Stopped"
        device_manager.get_device_by_type.return_value = mock_sipcenter
        with pytest.raises(AssertionError, match="not running"):
            sip_server_is_running(device_manager, vt_context)


class TestValidateUseCasePhoneRequirements:
    def test_pass_registers_and_teardown_kills(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
        phone1: MagicMock,
        phone2: MagicMock,
        fast_time: None,
    ) -> None:
        device_manager.get_device_by_type.return_value = mock_sipcenter
        device_manager.get_devices_by_type.return_value = {
            "phone1": phone1,
            "phone2": phone2,
        }
        datatable = [["phone"], ["phone1"], ["phone2"]]
        gen = _run_step(
            validate_use_case_phone_requirements,
            device_manager,
            vt_context,
            datatable,
        )
        assert vt_context.phone1 is phone1
        assert vt_context.phone2 is phone2
        _drive_teardown(gen)
        phone1.sip_phone.phone_kill.assert_called_once()
        phone2.sip_phone.phone_kill.assert_called_once()

    def test_fail_missing_phone(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
        phone1: MagicMock,
    ) -> None:
        device_manager.get_device_by_type.return_value = mock_sipcenter
        device_manager.get_devices_by_type.return_value = {"phone1": phone1}
        datatable = [["phone"], ["phone99"]]
        with pytest.raises(ValueError, match="not in the"):
            _run_step(
                validate_use_case_phone_requirements,
                device_manager,
                vt_context,
                datatable,
            )

    def test_teardown_swallows_kill_errors(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
        phone1: MagicMock,
        fast_time: None,
    ) -> None:
        device_manager.get_device_by_type.return_value = mock_sipcenter
        device_manager.get_devices_by_type.return_value = {"phone1": phone1}
        phone1.sip_phone.phone_kill.side_effect = RuntimeError("boom")
        datatable = [["phone"], ["phone1"]]
        gen = _run_step(
            validate_use_case_phone_requirements,
            device_manager,
            vt_context,
            datatable,
        )
        _drive_teardown(gen)  # must not raise


class TestPhoneRegistered:
    def test_pass_when_number_matches(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        phone_registered("phone1", "1001", context_with_phones)

    def test_fail_when_number_mismatches(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        with pytest.raises(AssertionError, match="has number"):
            phone_registered("phone1", "9999", context_with_phones)

    def test_fail_when_not_in_online_users(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        context_with_phones.sipcenter.sip_server.get_online_users.return_value = []
        with pytest.raises(AssertionError, match="not registered"):
            phone_registered("phone1", "1001", context_with_phones)


class TestAssignCallerCalleeRoles:
    def test_assigns_named_phones(
        self,
        context_with_phones: SimpleNamespace,
        phone1: MagicMock,
        phone2: MagicMock,
    ) -> None:
        # Reset the existing roles to confirm reassignment.
        context_with_phones.caller = None
        context_with_phones.callee = None
        assign_caller_callee_roles("phone1", "phone2", context_with_phones)
        assert context_with_phones.caller is phone1
        assert context_with_phones.callee is phone2


# ===========================================================================
# Main call flow
# ===========================================================================


class TestCallerCallsCallee:
    def test_dials_callees_number(
        self,
        context_with_phones: SimpleNamespace,
        phone1: MagicMock,
        phone2: MagicMock,
    ) -> None:
        caller_calls_callee(context_with_phones)
        phone1.sip_phone.dial.assert_called_once_with(phone2.sip_phone.number)


class TestPhoneShouldStartRinging:
    def test_callee_passes(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.wait_for_state.return_value = True
        phone_should_start_ringing("callee", context_with_phones)
        phone2.sip_phone.wait_for_state.assert_called_once_with("ringing", timeout=10)

    def test_caller_uses_dialing_state(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = True
        phone_should_start_ringing("caller", context_with_phones)
        phone1.sip_phone.wait_for_state.assert_called_once_with("dialing", timeout=10)

    def test_fail_not_ringing(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not start ringing"):
            phone_should_start_ringing("callee", context_with_phones)


class TestPhoneAnswersCall:
    def test_pass_when_already_ringing(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.is_ringing.return_value = True
        phone_answers_call("callee", context_with_phones)
        phone2.sip_phone.answer.assert_called_once()

    def test_fail_no_pending_call(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.is_ringing.return_value = True
        phone2.sip_phone.answer.return_value = False
        with pytest.raises(AssertionError, match="no pending incoming"):
            phone_answers_call("callee", context_with_phones)


class TestBothPhonesShouldBeConnected:
    def test_pass_when_both_connected(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        both_phones_should_be_connected(context_with_phones)

    def test_fail_when_caller_not_connected(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="caller"):
            both_phones_should_be_connected(context_with_phones)


class TestRtpMediaSessionEstablished:
    def test_pass_when_both_connected(
        self,
        context_with_phones: SimpleNamespace,
        phone1: MagicMock,
        phone2: MagicMock,
    ) -> None:
        phone1.sip_phone.is_connected.return_value = True
        phone2.sip_phone.is_connected.return_value = True
        rtp_media_session_established(context_with_phones)

    def test_fail_when_not_connected(
        self,
        context_with_phones: SimpleNamespace,
        phone1: MagicMock,
        phone2: MagicMock,
    ) -> None:
        phone1.sip_phone.is_connected.return_value = False
        phone2.sip_phone.is_connected.return_value = True
        with pytest.raises(AssertionError, match="RTP session not established"):
            rtp_media_session_established(context_with_phones)


class TestPhoneHangsUp:
    def test_calls_on_hook(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone_hangs_up("caller", context_with_phones)
        phone1.sip_phone.on_hook.assert_called_once()


class TestSipServerShouldTerminateCall:
    def test_pass_when_both_idle(self, context_with_phones: SimpleNamespace) -> None:
        sip_server_should_terminate_call(context_with_phones)

    def test_fail_when_caller_not_idle(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not terminate"):
            sip_server_should_terminate_call(context_with_phones)


class TestBothPhonesShouldReturnToIdle:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        both_phones_should_return_to_idle(context_with_phones)

    def test_fail_caller_stuck(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="caller"):
            both_phones_should_return_to_idle(context_with_phones)


class TestPhoneShouldReturnToIdle:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        phone_should_return_to_idle("caller", context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not return to idle"):
            phone_should_return_to_idle("caller", context_with_phones)


# ===========================================================================
# Exception path
# ===========================================================================


class TestPhoneIsIdle:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        phone_is_idle("caller", context_with_phones)

    def test_fail_when_not_idle(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.is_idle.return_value = False
        with pytest.raises(AssertionError, match="not in idle"):
            phone_is_idle("caller", context_with_phones)


class TestPhoneInActiveCall:
    def test_pass_with_third_phone(
        self,
        context_with_phones: SimpleNamespace,
        phone2: MagicMock,
        phone3: MagicMock,
        fast_time: None,
    ) -> None:
        # phone3 is the busy-maker; target is phone2 (callee).
        phone2.sip_phone.is_ringing.return_value = True
        gen = _run_step(phone_in_active_call, "callee", context_with_phones)
        phone3.sip_phone.dial.assert_called_once_with("1002")
        phone2.sip_phone.answer.assert_called_once()
        assert context_with_phones.busy_maker is phone3
        _drive_teardown(gen)
        phone3.sip_phone.on_hook.assert_called_once()

    def test_skip_when_no_third_phone(
        self, vt_context: SimpleNamespace, phone1: MagicMock
    ) -> None:
        vt_context.caller = phone1
        vt_context.callee = phone1
        vt_context.configured_phones = {"phone1": ("phone1", phone1)}
        gen = _run_step(phone_in_active_call, "caller", vt_context)
        # No busy_maker assigned — step yields without raising.
        assert not hasattr(vt_context, "busy_maker")
        _drive_teardown(gen)


class TestPhoneOffHook:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        phone_off_hook("caller", context_with_phones)

    def test_fail_when_not_idle(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.is_idle.return_value = False
        with pytest.raises(AssertionError, match="not in idle"):
            phone_off_hook("caller", context_with_phones)


class TestPhoneDialsCalleesNumber:
    def test_pass_and_teardown(
        self,
        context_with_phones: SimpleNamespace,
        phone1: MagicMock,
    ) -> None:
        gen = _run_step(
            phone_dials_callees_number, "caller", "callee", context_with_phones
        )
        phone1.sip_phone.dial.assert_called_once_with("1002")
        _drive_teardown(gen)
        phone1.sip_phone.on_hook.assert_called_once()


class TestPhoneDialsInvalidNumber:
    def test_pass_and_teardown(
        self,
        context_with_phones: SimpleNamespace,
        phone1: MagicMock,
    ) -> None:
        gen = _run_step(phone_dials_invalid_number, "caller", context_with_phones)
        phone1.sip_phone.dial.assert_called_once_with("9999")
        _drive_teardown(gen)
        phone1.sip_phone.on_hook.assert_called_once()

    def test_swallows_dial_exception(
        self,
        context_with_phones: SimpleNamespace,
        phone1: MagicMock,
    ) -> None:
        phone1.sip_phone.dial.side_effect = RuntimeError("boom")
        gen = _run_step(phone_dials_invalid_number, "caller", context_with_phones)
        _drive_teardown(gen)


class TestPhoneRejectsCall:
    def test_pass(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone_rejects_call("callee", context_with_phones)
        phone2.sip_phone.reply_with_code.assert_called_once_with(603)

    def test_fail_when_not_idle_after_reject(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not return to idle"):
            phone_rejects_call("callee", context_with_phones)


class TestCalleeRejectsCall:
    def test_pass(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        callee_rejects_call(context_with_phones)
        phone2.sip_phone.reply_with_code.assert_called_once_with(603)

    def test_fail_when_stuck(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not return to idle"):
            callee_rejects_call(context_with_phones)


class TestPhoneDoesNotAnswer:
    def test_smoke(
        self,
        context_with_phones: SimpleNamespace,
        fast_time: None,
    ) -> None:
        # 35-second sleep is no-op'd by fast_time.
        phone_does_not_answer("callee", context_with_phones)


class TestEitherPartyHangsUpOnFailure:
    def test_calls_caller_on_hook(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        either_party_hangs_up_on_failure(context_with_phones)
        phone1.sip_phone.on_hook.assert_called_once()

    def test_swallows_on_hook_error(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.on_hook.side_effect = RuntimeError("boom")
        either_party_hangs_up_on_failure(context_with_phones)  # must not raise


# ===========================================================================
# Then steps
# ===========================================================================


class TestSipServerSendsResponse:
    def test_pass_caller_idle_and_log_match(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        sip_server_sends_response("404 Not Found", context_with_phones)

    def test_fail_when_caller_not_idle(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="never returned to idle"):
            sip_server_sends_response("404 Not Found", context_with_phones)

    def test_fail_when_log_missing(self, context_with_phones: SimpleNamespace) -> None:
        context_with_phones.sipcenter.sip_server.verify_sip_message.return_value = False
        with pytest.raises(AssertionError, match="not found in sipcenter log"):
            sip_server_sends_response("404 Not Found", context_with_phones)


class TestPhonePlaysBusyToneOrError:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        phone_plays_busy_tone_or_error("caller", context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not return to idle"):
            phone_plays_busy_tone_or_error("caller", context_with_phones)


class TestCalleeSendsBusyResponse:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        callee_sends_busy_response(context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="caller did not return to idle"):
            callee_sends_busy_response(context_with_phones)


class TestCallerPlaysBusyTone:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        caller_plays_busy_tone(context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not return to idle"):
            caller_plays_busy_tone(context_with_phones)


class TestSipServerSendsTimeout:
    def test_pass(
        self,
        context_with_phones: SimpleNamespace,
        fast_time: None,
        phone1: MagicMock,
    ) -> None:
        # First wait succeeds (idle reached), log shows 408.
        sip_server_sends_timeout(context_with_phones)

    def test_fail_when_caller_never_idle(
        self,
        context_with_phones: SimpleNamespace,
        fast_time: None,
        phone1: MagicMock,
    ) -> None:
        phone1.sip_phone.is_idle.return_value = False
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not return to idle"):
            sip_server_sends_timeout(context_with_phones)


class TestCallerStopsRingingIndication:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        caller_stops_ringing_indication(context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.is_ringing.return_value = True
        with pytest.raises(AssertionError, match="still ringing"):
            caller_stops_ringing_indication(context_with_phones)


class TestSipServerSendsRejection:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        sip_server_sends_rejection(context_with_phones)

    def test_fail_when_log_missing(self, context_with_phones: SimpleNamespace) -> None:
        context_with_phones.sipcenter.sip_server.verify_sip_message.return_value = False
        with pytest.raises(AssertionError, match="not found in sipcenter log"):
            sip_server_sends_rejection(context_with_phones)


class TestCallerPlaysRejectionTone:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        caller_plays_rejection_tone(context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not return to idle"):
            caller_plays_rejection_tone(context_with_phones)


class TestSipSignalingCompletes:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        sip_signaling_completes(context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="signaling incomplete"):
            sip_signaling_completes(context_with_phones)


class TestNullAudioStubs:
    """The two ``--null-audio`` placeholders are pure pass-through prints."""

    def test_rtp_media_fails_returns_none(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        assert rtp_media_fails(context_with_phones) is None

    def test_parties_experience_no_audio_returns_none(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        assert parties_experience_no_audio(context_with_phones) is None


# ===========================================================================
# UC-SIP-02 — hold and resume
# ===========================================================================


class TestSipServerIsRunningShort:
    def test_pass(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
    ) -> None:
        device_manager.get_device_by_type.return_value = mock_sipcenter
        sip_server_is_running_short(device_manager, vt_context)
        assert vt_context.sipcenter is mock_sipcenter

    def test_fail(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
    ) -> None:
        mock_sipcenter.sip_server.get_status.return_value = "Stopped"
        device_manager.get_device_by_type.return_value = mock_sipcenter
        with pytest.raises(AssertionError, match="not running"):
            sip_server_is_running_short(device_manager, vt_context)


class TestAtLeastTwoPhonesRegistered:
    def test_pass_and_teardown(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sipcenter: MagicMock,
        phone1: MagicMock,
        phone2: MagicMock,
        fast_time: None,
    ) -> None:
        device_manager.get_device_by_type.return_value = mock_sipcenter
        device_manager.get_devices_by_type.return_value = {
            "phone1": phone1,
            "phone2": phone2,
        }
        gen = _run_step(at_least_two_phones_registered, device_manager, vt_context)
        assert vt_context.phone1 is phone1
        assert vt_context.phone2 is phone2
        _drive_teardown(gen)
        phone1.sip_phone.phone_kill.assert_called_once()
        phone2.sip_phone.phone_kill.assert_called_once()


class TestPhoneNDialsPhoneM:
    def test_phone1_dials_phone2(
        self,
        context_with_phones: SimpleNamespace,
        phone1: MagicMock,
        phone2: MagicMock,
    ) -> None:
        phone1_dials_phone2(context_with_phones)
        phone1.sip_phone.dial.assert_called_once_with(phone2.sip_phone.number)


class TestPhoneAnswersIncomingCall:
    def test_pass(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.is_ringing.return_value = True
        phone_answers_incoming_call("phone2", context_with_phones)
        phone2.sip_phone.answer.assert_called_once()

    def test_fail_no_pending_call(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.is_ringing.return_value = True
        phone2.sip_phone.answer.return_value = False
        with pytest.raises(AssertionError, match="no pending incoming"):
            phone_answers_incoming_call("phone2", context_with_phones)


class TestPhonePlacesCallOnHold:
    def test_calls_place_call_onhold(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone_places_call_on_hold("phone1", context_with_phones)
        phone1.sip_phone.place_call_onhold.assert_called_once()


class TestPhoneIsInHoldState:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        phone_is_in_hold_state("phone1", context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not reach hold"):
            phone_is_in_hold_state("phone1", context_with_phones)


class TestPhoneIndicatesHoldMediaInactive:
    def test_pass(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.is_connected.return_value = True
        phone_indicates_hold_media_inactive("phone2", context_with_phones)

    def test_fail_when_not_connected(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.is_connected.return_value = False
        with pytest.raises(AssertionError, match="no longer connected"):
            phone_indicates_hold_media_inactive("phone2", context_with_phones)

    def test_fail_when_no_active_dialog(
        self, context_with_phones: SimpleNamespace, phone2: MagicMock
    ) -> None:
        phone2.sip_phone.is_connected.return_value = True
        context_with_phones.sipcenter.sip_server.get_active_calls.return_value = 0
        with pytest.raises(AssertionError, match="no active dialog"):
            phone_indicates_hold_media_inactive("phone2", context_with_phones)


class TestPhoneResumesHeldCall:
    def test_calls_place_call_offhold(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone_resumes_held_call("phone1", context_with_phones)
        phone1.sip_phone.place_call_offhold.assert_called_once()


class TestPhoneIsConnected:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        phone_is_connected("phone1", context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not reach connected"):
            phone_is_connected("phone1", context_with_phones)


class TestSipServerHasExactlyNActiveDialog:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        context_with_phones.sipcenter.sip_server.get_active_calls.return_value = 1
        sip_server_has_exactly_n_active_dialog("1", context_with_phones)

    def test_fail(self, context_with_phones: SimpleNamespace) -> None:
        context_with_phones.sipcenter.sip_server.get_active_calls.return_value = 0
        with pytest.raises(AssertionError, match="active-dialog count mismatch"):
            sip_server_has_exactly_n_active_dialog("1", context_with_phones)


class TestSipServerHasNActiveDialogs:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        context_with_phones.sipcenter.sip_server.get_active_calls.return_value = 0
        sip_server_has_n_active_dialogs("0", context_with_phones)

    def test_fail_after_polling(
        self, context_with_phones: SimpleNamespace, fast_time: None
    ) -> None:
        context_with_phones.sipcenter.sip_server.get_active_calls.return_value = 5
        with pytest.raises(AssertionError, match="did not reach 0"):
            sip_server_has_n_active_dialogs("0", context_with_phones)


class TestPhoneNHangsUp:
    def test_phone1_hangs_up(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1_hangs_up(context_with_phones)
        phone1.sip_phone.on_hook.assert_called_once()


class TestBothPhonesReturnToIdle:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        both_phones_return_to_idle(context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="phone1 did not return to idle"):
            both_phones_return_to_idle(context_with_phones)


# ===========================================================================
# UC-SIP-03 — voicemail
# ===========================================================================


class TestVoicemailSidecarRunningAndRegistered:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        with patch("subprocess.run") as mock_run:
            mock_run.side_effect = [
                SimpleNamespace(stdout="true\n", stderr=""),
                SimpleNamespace(stdout="<entry> Registered </entry>\n", stderr=""),
            ]
            voicemail_sidecar_running_and_registered(context_with_phones)

    def test_fail_when_container_not_running(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = SimpleNamespace(stdout="false\n", stderr="")
            with pytest.raises(AssertionError, match="not running"):
                voicemail_sidecar_running_and_registered(context_with_phones)

    def test_fail_when_not_registered(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        with patch("subprocess.run") as mock_run:
            mock_run.side_effect = [
                SimpleNamespace(stdout="true\n", stderr=""),
                SimpleNamespace(stdout="<no registrations>\n", stderr=""),
            ]
            with pytest.raises(AssertionError, match="no 'Registered'"):
                voicemail_sidecar_running_and_registered(context_with_phones)


class TestPhoneHasVoicemailEnabled:
    def test_pass_and_teardown_clears(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        gen = _run_step(phone_has_voicemail_enabled, "phone1", context_with_phones)
        # Setup ran two execute_command calls (DELETE + INSERT).
        assert context_with_phones.sipcenter.execute_command.call_count >= 2
        _drive_teardown(gen)
        # Teardown ran a DELETE — total is now ≥ 3.
        assert context_with_phones.sipcenter.execute_command.call_count >= 3

    def test_teardown_swallows_errors(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        gen = _run_step(phone_has_voicemail_enabled, "phone1", context_with_phones)
        context_with_phones.sipcenter.execute_command.side_effect = RuntimeError(
            "db gone"
        )
        _drive_teardown(gen)  # must not raise


class TestPhoneHasNoPendingVoicemail:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        context_with_phones.sipcenter.sip_server.get_voicemail_count.return_value = 0
        phone_has_no_pending_voicemail("phone1", context_with_phones)
        context_with_phones.sipcenter.sip_server.clear_voicemail.assert_called_once()

    def test_fail_when_residual_messages(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        context_with_phones.sipcenter.sip_server.get_voicemail_count.return_value = 2
        with pytest.raises(AssertionError, match="still has 2 voicemail"):
            phone_has_no_pending_voicemail("phone1", context_with_phones)


class TestPhoneDoesNotAnswerNoAnswerTimeout:
    def test_smoke(self, context_with_phones: SimpleNamespace, fast_time: None) -> None:
        phone_does_not_answer_no_answer_timeout("phone1", context_with_phones)


class TestSipServerReroutesToVoicemail:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        sip_server_reroutes_to_voicemail(context_with_phones)

    def test_fail_when_not_logged(self, context_with_phones: SimpleNamespace) -> None:
        context_with_phones.sipcenter.sip_server.verify_sip_message.return_value = False
        with pytest.raises(AssertionError, match="\\[VOICEMAIL\\]"):
            sip_server_reroutes_to_voicemail(context_with_phones)


class TestPhoneHearsVoicemailGreeting:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        phone_hears_voicemail_greeting("phone1", context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.wait_for_state.return_value = False
        with pytest.raises(AssertionError, match="did not reach connected"):
            phone_hears_voicemail_greeting("phone1", context_with_phones)


class TestPhoneLeavesVoicemailMessage:
    def test_runs_dtmf_and_hangup(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock, fast_time: None
    ) -> None:
        phone_leaves_voicemail_message("phone1", context_with_phones)
        phone1.sip_phone.press_buttons.assert_called_once_with("1")
        phone1.sip_phone.on_hook.assert_called_once()


class TestPhoneMailboxHasNUnheardMessage:
    def test_pass(self, context_with_phones: SimpleNamespace) -> None:
        context_with_phones.sipcenter.sip_server.get_voicemail_count.return_value = 1
        phone_mailbox_has_n_unheard_message("phone1", "1", context_with_phones)

    def test_fail_after_polling(
        self, context_with_phones: SimpleNamespace, fast_time: None
    ) -> None:
        context_with_phones.sipcenter.sip_server.get_voicemail_count.return_value = 0
        with pytest.raises(AssertionError, match="did not reach 1"):
            phone_mailbox_has_n_unheard_message("phone1", "1", context_with_phones)


class TestPhoneMwiIndicatorIsActive:
    def test_pass(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.has_mwi_indicator.return_value = True
        phone_mwi_indicator_is_active("phone1", context_with_phones)

    def test_fail(self, context_with_phones: SimpleNamespace, fast_time: None) -> None:
        # has_mwi_indicator default is False; with fast_time the loop times out.
        with pytest.raises(AssertionError, match="did not become active"):
            phone_mwi_indicator_is_active("phone1", context_with_phones)


class TestPhoneHasNUnheardVoicemailMessage:
    def test_sets_mwi_for_n_positive(
        self, context_with_phones: SimpleNamespace
    ) -> None:
        phone_has_n_unheard_voicemail_message("phone1", "2", context_with_phones)
        context_with_phones.sipcenter.sip_server.set_mwi_status.assert_called_once_with(
            "sip:1001@sipcenter", True
        )

    def test_sets_mwi_for_n_zero(self, context_with_phones: SimpleNamespace) -> None:
        phone_has_n_unheard_voicemail_message("phone1", "0", context_with_phones)
        context_with_phones.sipcenter.sip_server.set_mwi_status.assert_called_once_with(
            "sip:1001@sipcenter", False
        )


class TestSipServerClearsVoicemail:
    def test_clears_and_publishes(self, context_with_phones: SimpleNamespace) -> None:
        sip_server_clears_voicemail("phone1", context_with_phones)
        context_with_phones.sipcenter.sip_server.clear_voicemail.assert_called_once_with(
            "1001"
        )
        context_with_phones.sipcenter.sip_server.set_mwi_status.assert_called_once_with(
            "sip:1001@sipcenter", False
        )


class TestPhoneMwiIndicatorIsInactive:
    def test_pass(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock
    ) -> None:
        phone1.sip_phone.has_mwi_indicator.return_value = False
        phone_mwi_indicator_is_inactive("phone1", context_with_phones)

    def test_fail(
        self, context_with_phones: SimpleNamespace, phone1: MagicMock, fast_time: None
    ) -> None:
        phone1.sip_phone.has_mwi_indicator.return_value = True
        with pytest.raises(AssertionError, match="did not become inactive"):
            phone_mwi_indicator_is_inactive("phone1", context_with_phones)
