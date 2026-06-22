"""Unit tests for NcNetworkProbeImpl."""

from __future__ import annotations

from unittest.mock import MagicMock

from cpe_plugin.devices.impls.network_probe import NcNetworkProbeImpl


def _impl_with_output(output: str) -> tuple[NcNetworkProbeImpl, MagicMock]:
    device = MagicMock()
    device.execute_command.return_value = output
    return NcNetworkProbeImpl(device), device


class TestTcpCanConnect:
    def test_returns_true_when_probe_succeeds(self):
        impl, device = _impl_with_output(
            "Connection to 172.25.1.1 80 succeeded!\nPROBE_RC=0\n"
        )

        result = impl.tcp_can_connect("172.25.1.1", 80)

        cmd = device.execute_command.call_args.args[0]
        assert "nc -z -w 5 172.25.1.1 80" in cmd
        assert result is True

    def test_returns_false_when_probe_blocked(self):
        impl, _ = _impl_with_output("PROBE_RC=1\n")
        assert impl.tcp_can_connect("10.0.0.1", 80) is False

    def test_returns_false_when_probe_times_out(self):
        impl, _ = _impl_with_output("PROBE_RC=124\n")
        assert impl.tcp_can_connect("10.0.0.1", 80) is False

    def test_honours_explicit_timeout(self):
        impl, device = _impl_with_output("PROBE_RC=0\n")
        impl.tcp_can_connect("10.0.0.1", 443, timeout=10)
        cmd = device.execute_command.call_args.args[0]
        assert "nc -z -w 10 10.0.0.1 443" in cmd

    def test_returns_false_when_marker_missing(self):
        impl, _ = _impl_with_output("garbled output")
        assert impl.tcp_can_connect("10.0.0.1", 80) is False


class TestIcmpCanReach:
    def test_returns_true_when_echo_answered(self):
        impl, device = _impl_with_output("1 packets received\nPROBE_RC=0\n")
        result = impl.icmp_can_reach("172.25.1.1")
        cmd = device.execute_command.call_args.args[0]
        assert "ping -c 1 -W 5 172.25.1.1" in cmd
        assert result is True

    def test_returns_false_when_unanswered(self):
        impl, _ = _impl_with_output("PROBE_RC=1\n")
        assert impl.icmp_can_reach("10.0.0.1") is False

    def test_honours_count_and_timeout(self):
        impl, device = _impl_with_output("PROBE_RC=0\n")
        impl.icmp_can_reach("10.0.0.1", count=3, timeout=2)
        cmd = device.execute_command.call_args.args[0]
        assert "ping -c 3 -W 2 10.0.0.1" in cmd


class TestUdpCanReach:
    def test_returns_true_when_reply_received(self):
        impl, device = _impl_with_output("PROBE_RC=0\n")
        result = impl.udp_can_reach("172.25.1.1", 53)
        cmd = device.execute_command.call_args.args[0]
        assert "nc -u -z -w 5 172.25.1.1 53" in cmd
        assert result is True

    def test_returns_false_when_no_reply(self):
        impl, _ = _impl_with_output("PROBE_RC=1\n")
        assert impl.udp_can_reach("10.0.0.1", 53) is False
