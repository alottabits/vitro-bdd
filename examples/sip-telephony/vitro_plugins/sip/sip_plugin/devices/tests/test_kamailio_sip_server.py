from argparse import Namespace
from unittest.mock import MagicMock, patch

import pytest

from sip_plugin.devices.kamailio_sip_server import KamailioSipServer


@pytest.fixture
def device_config():
    return {
        "name": "sipcenter",
        "type": "linux_sip_server",
        "connection_type": "local_cmd",
        "conn_cmd": ["docker exec -i sipcenter bash -i"],
        "ipv4_addr": "172.25.1.5",
        "ipv6_addr": "2001:dead:beef:2::5",
    }


@pytest.fixture
def cmdline_args():
    return Namespace()


@pytest.fixture
def srv(device_config, cmdline_args):
    with patch("sip_plugin.devices.kamailio_sip_server.open_console"):
        return KamailioSipServer(device_config, cmdline_args)


# ----------------------------------------------------------------------
# Core properties + lifecycle
# ----------------------------------------------------------------------


def test_properties(srv):
    assert srv.device_type == "linux_sip_server"
    assert srv.sip_server.name == "sipcenter"
    assert srv.sip_server.ipv4_addr == "172.25.1.5"
    assert srv.sip_server.ipv6_addr == "2001:dead:beef:2::5"


def test_get_status_returns_running_on_uptime_match(srv):
    """get_status() returns 'Running' when kamcmd core.uptime responds."""
    srv.execute_command = MagicMock(
        return_value="{\n\tnow: Wed Apr 22 10:00:00 2026\n\tuptime: [1d 2h 3m 4s]\n}"
    )
    assert srv.sip_server.get_status() == "Running"


def test_get_status_returns_stopped_on_kamcmd_failure(srv):
    """get_status() returns 'Stopped' when kamcmd core.uptime fails."""
    srv.execute_command = MagicMock(return_value="ERROR: can't connect to ctl socket\n")
    assert srv.sip_server.get_status() == "Stopped"


def test_start_uses_service_wrapper(srv):
    srv.execute_command = MagicMock(return_value="")
    srv.sip_server.start()
    srv.execute_command.assert_called_once_with("service kamailio start")


def test_stop_uses_service_wrapper(srv):
    srv.execute_command = MagicMock(return_value="")
    srv.sip_server.stop()
    srv.execute_command.assert_called_once_with("service kamailio stop")


def test_restart_uses_service_wrapper(srv):
    srv.execute_command = MagicMock(return_value="")
    srv.sip_server.restart()
    srv.execute_command.assert_called_once_with("service kamailio restart")


# ----------------------------------------------------------------------
# vitro_device_boot
# ----------------------------------------------------------------------


def test_vitro_device_boot_succeeds_when_uptime_reached(
    srv, device_config, cmdline_args
):
    """Boot returns successfully once kamcmd core.uptime responds."""
    # First poll returns a transient error; second returns uptime.
    srv.execute_command = MagicMock(
        side_effect=[
            "ERROR: can't connect to ctl socket\n",
            "{ now: Wed Apr 22 10:00:00 2026 uptime: [0d 0h 0m 5s] }",
        ]
    )
    with (
        patch("sip_plugin.devices.kamailio_sip_server.open_console"),
        patch("time.sleep"),
    ):
        srv.vitro_device_boot(device_config, cmdline_args, device_manager=None)
    # At least two probe calls — we do NOT invoke killall / direct kamailio.
    calls = [c.args[0] for c in srv.execute_command.call_args_list]
    assert all("kamcmd core.uptime" in c for c in calls)
    assert not any("killall" in c for c in calls)
    assert not any("/usr/sbin/kamailio" in c for c in calls)


def test_vitro_device_boot_timeout_raises(srv, device_config, cmdline_args):
    """Boot raises RuntimeError if kamcmd never responds within 60s."""
    srv.execute_command = MagicMock(return_value="ERROR: can't connect\n")
    # Fake monotonic clock: start at 0, then jump past the 60s deadline.
    times = iter([0.0, 10.0, 70.0])
    with (
        patch("sip_plugin.devices.kamailio_sip_server.open_console"),
        patch("time.sleep"),
        patch("time.monotonic", side_effect=lambda: next(times)),
    ):
        with pytest.raises(RuntimeError, match="did not become responsive"):
            srv.vitro_device_boot(device_config, cmdline_args, device_manager=None)


# ----------------------------------------------------------------------
# Call / media observability
# ----------------------------------------------------------------------


def test_get_online_users_parses_ul_dump(srv):
    srv.execute_command = MagicMock(
        return_value=(
            "Domain:: location table=512 records=3\n"
            "\tAOR:: 1000\n\tAOR:: 2000\n\tAOR:: 3000\n"
        )
    )
    users = srv.sip_server.get_online_users()
    assert "1000" in users
    assert "2000" in users
    assert "3000" in users


def test_add_user_invokes_kamctl(srv):
    srv.execute_command = MagicMock(return_value="new user added")
    srv.sip_server.add_user("4000", password="secret")
    srv.execute_command.assert_called_once()
    cmd = srv.execute_command.call_args[0][0]
    assert "kamctl add 4000" in cmd


def test_set_and_get_expire_timer(srv):
    srv.execute_command = MagicMock(return_value="300")
    srv.sip_server.set_expire_timer(300)
    assert srv.sip_server.get_expire_timer() == 300


def test_get_active_calls_parses_dlg_stats(srv):
    """get_active_calls() extracts the ``ongoing`` int from dlg.stats_active."""
    srv.execute_command = MagicMock(
        return_value=(
            "{\n\tstarting: 0\n\tconnecting: 0\n\tongoing: 3\n\tanswering: 0\n}\n"
        )
    )
    assert srv.sip_server.get_active_calls() == 3


def test_get_active_calls_returns_zero_when_no_match(srv):
    srv.execute_command = MagicMock(return_value="ERROR: dlg.stats_active: unknown\n")
    assert srv.sip_server.get_active_calls() == 0


def test_get_rtpengine_stats_parses_ctl_output(srv):
    """get_rtpengine_stats() parses ``rtpengine-ctl list numsessions``."""
    srv.execute_command = MagicMock(
        return_value=(
            "Current sessions own: 2\n"
            "Current sessions foreign: 0\n"
            "Current sessions total: 2\n"
        )
    )
    stats = srv.sip_server.get_rtpengine_stats()
    assert stats == {"engaged": True, "sessions": 2}


def test_get_rtpengine_stats_returns_idle_when_no_sessions(srv):
    srv.execute_command = MagicMock(
        return_value=("Current sessions own: 0\nCurrent sessions total: 0\n")
    )
    stats = srv.sip_server.get_rtpengine_stats()
    assert stats == {"engaged": False, "sessions": 0}


def test_verify_sip_message_greps_log_file(srv):
    """verify_sip_message() tails /var/log/kamailio/kamailio.log."""
    srv.execute_command = MagicMock(
        return_value=(
            "2026-04-22 10:00:00 sipcenter /usr/sbin/kamailio[123]: "
            "INFO: INVITE from sip:1000@sipcenter to sip:2000@sipcenter\n"
        )
    )
    assert srv.sip_server.verify_sip_message("INVITE") is True
    cmd = srv.execute_command.call_args[0][0]
    assert "/var/log/kamailio/kamailio.log" in cmd


def test_verify_sip_message_returns_false_when_absent(srv):
    srv.execute_command = MagicMock(return_value="kamailio[123]: REGISTER ok\n")
    with patch("time.sleep"):
        assert srv.sip_server.verify_sip_message("BYE", timeout=1) is False


def test_verify_sip_message_honours_since_marker(srv):
    """When *since* is given, only text after the marker is searched."""
    srv.execute_command = MagicMock(
        return_value=("line A: INVITE\nline B: MARKER\nline C: BYE\n")
    )
    # INVITE appears before MARKER — must not match.
    assert (
        srv.sip_server.verify_sip_message(
            "INVITE",
            since="MARKER",
            timeout=1,
        )
        is False
    )
    # BYE appears after MARKER — must match.
    assert (
        srv.sip_server.verify_sip_message(
            "BYE",
            since="MARKER",
            timeout=1,
        )
        is True
    )


# ----------------------------------------------------------------------
# Voicemail
# ----------------------------------------------------------------------


def test_get_voicemail_count_parses_asterisk_table(srv):
    """get_voicemail_count() parses the ``voicemail show users`` table."""
    fake_stdout = (
        "Context    Mbox   User                      Zone   NewMsg\n"
        "default    1000   Alice                     --     2\n"
        "default    1001   Bob                       --     0\n"
    )
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(stdout=fake_stdout, returncode=0)
        assert srv.sip_server.get_voicemail_count("1000") == 2
        assert srv.sip_server.get_voicemail_count("1001") == 0


def test_get_voicemail_count_returns_zero_when_user_absent(srv):
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(stdout="", returncode=0)
        assert srv.sip_server.get_voicemail_count("9999") == 0


def test_clear_voicemail_shells_out_to_voicemail_container(srv):
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(stdout="", returncode=0)
        srv.sip_server.clear_voicemail("1000")
    mock_run.assert_called_once()
    argv = mock_run.call_args[0][0]
    assert argv[:3] == ["docker", "exec", "voicemail"]
    joined = " ".join(argv)
    assert "/var/spool/asterisk/voicemail/default/1000/INBOX" in joined


# ----------------------------------------------------------------------
# MWI
# ----------------------------------------------------------------------


def test_get_mwi_status_parses_presentity_body(srv):
    """get_mwi_status() parses a Messages-Waiting / Voice-Message body."""
    srv.execute_command = MagicMock(
        return_value=("Messages-Waiting: yes\r\nVoice-Message: 2/1 (0/0)\n")
    )
    status = srv.sip_server.get_mwi_status("1000")
    assert status == {"waiting": True, "new": 2, "old": 1}


def test_get_mwi_status_parses_no_waiting(srv):
    srv.execute_command = MagicMock(
        return_value=("Messages-Waiting: no\r\nVoice-Message: 0/0 (0/0)\n")
    )
    status = srv.sip_server.get_mwi_status("1000")
    assert status == {"waiting": False, "new": 0, "old": 0}


def test_get_mwi_status_handles_empty_row(srv):
    srv.execute_command = MagicMock(return_value="")
    status = srv.sip_server.get_mwi_status("1000")
    assert status == {"waiting": False, "new": 0, "old": 0}


def _extract_jsonrpc_payload(execute_command_mock):
    """Pull the JSON-RPC body out of the curl command passed to execute_command."""
    import json
    import re

    cmd = execute_command_mock.call_args.args[0]
    assert "curl" in cmd and "http://172.25.1.5:8080/" in cmd
    m = re.search(r"-d '(\{.*\})'", cmd, re.DOTALL)
    assert m, f"no JSON body found in curl command: {cmd}"
    return json.loads(m.group(1))


def test_set_mwi_status_posts_pua_publish(srv):
    """set_mwi_status() issues a JSONRPC pua.publish via docker-exec curl.

    The presentity_uri is keyed by the sipcenter IP (not the FQDN). This is
    intentional and verified empirically: pjsua phones in this testbed are
    started with ``--id sip:<num>@<sipcenter-ipv4>`` (the phones don't have
    FQDNs of their own), and pjsua's MWI subscription uses that same
    IP-form URI as the SUBSCRIBE Request-URI::

        SUBSCRIBE sip:2000@172.25.1.5 SIP/2.0
        Event: message-summary

    Kamailio stores the active_watchers row under that exact URI. For
    pua.publish to fire a NOTIFY back to phone2, set_mwi_status must
    publish under the same key. (notify_presence/subscribe_to_user use
    FQDN-form because they operate on the presentity table via a
    server-initiated flow that never crosses the wire — different table,
    different keying convention.)
    """
    srv.execute_command = MagicMock(return_value="")
    srv.sip_server.set_mwi_status("1000", waiting=True)
    payload = _extract_jsonrpc_payload(srv.execute_command)
    assert payload["method"] == "pua.publish"
    assert payload["params"][0] == "sip:1000@172.25.1.5"
    assert payload["params"][2] == "message-summary"
    assert "Messages-Waiting: yes" in payload["params"][-1]


def test_set_mwi_status_off(srv):
    srv.execute_command = MagicMock(return_value="")
    srv.sip_server.set_mwi_status("1000", waiting=False)
    payload = _extract_jsonrpc_payload(srv.execute_command)
    assert "Messages-Waiting: no" in payload["params"][-1]


# ----------------------------------------------------------------------
# Presence
# ----------------------------------------------------------------------


def test_get_user_presence_maps_basic_open_to_online(srv):
    srv.execute_command = MagicMock(
        return_value=(
            "<?xml version='1.0'?><presence><tuple>"
            "<status><basic>open</basic></status></tuple></presence>"
        )
    )
    assert srv.sip_server.get_user_presence("1000") == "online"


def test_get_user_presence_maps_basic_closed_to_offline(srv):
    srv.execute_command = MagicMock(
        return_value=(
            "<?xml version='1.0'?><presence><tuple>"
            "<status><basic>closed</basic></status></tuple></presence>"
        )
    )
    assert srv.sip_server.get_user_presence("1000") == "offline"


def test_get_user_presence_returns_unknown_when_row_absent(srv):
    srv.execute_command = MagicMock(return_value="")
    assert srv.sip_server.get_user_presence("9999") == "unknown"


def test_subscribe_to_user_posts_pua_subscribe(srv):
    srv.execute_command = MagicMock(return_value="")
    srv.sip_server.subscribe_to_user("1000", "2000")
    payload = _extract_jsonrpc_payload(srv.execute_command)
    assert payload["method"] == "pua.subscribe"
    assert "sip:1000@sipcenter.vitro.com" in payload["params"]
    assert "sip:2000@sipcenter.vitro.com" in payload["params"]
    assert "presence" in payload["params"]


def test_notify_presence_posts_pidf_open_for_online(srv):
    srv.execute_command = MagicMock(return_value="")
    srv.sip_server.notify_presence("1000", "online")
    payload = _extract_jsonrpc_payload(srv.execute_command)
    assert payload["method"] == "pua.publish"
    assert payload["params"][2] == "presence"
    assert "<basic>open</basic>" in payload["params"][-1]


def test_notify_presence_posts_pidf_closed_for_offline(srv):
    srv.execute_command = MagicMock(return_value="")
    srv.sip_server.notify_presence("1000", "offline")
    payload = _extract_jsonrpc_payload(srv.execute_command)
    assert "<basic>closed</basic>" in payload["params"][-1]


# ----------------------------------------------------------------------
# Offline SIP MESSAGE
# ----------------------------------------------------------------------


def test_send_offline_message_raises_documented_not_implemented(srv):
    """MVP stub: raises NotImplementedError with a pointer to sub-project 4."""
    with pytest.raises(NotImplementedError, match="sub-project 4"):
        srv.sip_server.send_offline_message("1000", "2000", "hello")


def test_get_offline_messages_parses_silo_rows(srv):
    srv.execute_command = MagicMock(
        return_value=(
            "sip:1000@sipcenter.vitro.com\thello there\t2026-04-22 10:00:00\n"
            "sip:1001@sipcenter.vitro.com\tsecond msg\t2026-04-22 10:01:00\n"
        )
    )
    msgs = srv.sip_server.get_offline_messages("2000")
    assert len(msgs) == 2
    assert msgs[0] == {
        "from": "sip:1000@sipcenter.vitro.com",
        "body": "hello there",
        "timestamp": "2026-04-22 10:00:00",
    }


def test_get_offline_messages_returns_empty_when_none(srv):
    srv.execute_command = MagicMock(return_value="")
    assert srv.sip_server.get_offline_messages("2000") == []


def test_clear_offline_messages_issues_delete(srv):
    srv.execute_command = MagicMock(return_value="")
    srv.sip_server.clear_offline_messages("2000")
    cmd = srv.execute_command.call_args[0][0]
    assert "DELETE FROM silo" in cmd
    assert "username='2000'" in cmd
