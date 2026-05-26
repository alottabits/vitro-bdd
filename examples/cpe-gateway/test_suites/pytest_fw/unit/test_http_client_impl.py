"""Unit tests for CurlHttpClientImpl."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from cpe_plugin.devices.impls.http_client import CurlHttpClientImpl


def _impl_with_output(output: str) -> tuple[CurlHttpClientImpl, MagicMock]:
    device = MagicMock()
    device.execute_command.return_value = output
    return CurlHttpClientImpl(device), device


class TestCurl:
    def test_returns_true_on_any_http_response(self):
        impl, device = _impl_with_output("HTTP_CODE=200\n")

        result = impl.curl("172.25.1.2", protocol="http")

        cmd = device.execute_command.call_args.args[0]
        assert "http://172.25.1.2/" in cmd
        assert "--max-time 5" in cmd
        assert result is True

    def test_returns_true_on_4xx_response(self):
        impl, _ = _impl_with_output("HTTP_CODE=403\n")
        assert impl.curl("172.25.1.2", protocol="http") is True

    def test_returns_false_when_curl_could_not_connect(self):
        impl, _ = _impl_with_output("HTTP_CODE=000\n")
        assert impl.curl("172.25.1.2", protocol="http") is False

    def test_appends_port_when_supplied(self):
        impl, device = _impl_with_output("HTTP_CODE=200\n")

        impl.curl("172.25.1.2", protocol="http", port=8080)

        cmd = device.execute_command.call_args.args[0]
        assert "http://172.25.1.2:8080/" in cmd

    def test_passes_through_explicit_url(self):
        impl, device = _impl_with_output("HTTP_CODE=200\n")

        impl.curl("https://example.com/path", protocol="https")

        cmd = device.execute_command.call_args.args[0]
        assert "https://example.com/path" in cmd

    def test_returns_false_when_marker_missing(self):
        impl, _ = _impl_with_output("nothing useful")
        assert impl.curl("172.25.1.2", protocol="http") is False


class TestHttpGet:
    def test_returns_parsed_http_result(self):
        impl, device = _impl_with_output(
            "HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhello"
        )

        result = impl.http_get("http://172.25.1.2/")

        cmd = device.execute_command.call_args.args[0]
        assert "curl -s -i" in cmd
        assert "http://172.25.1.2/" in cmd
        assert result.code == "200"

    def test_uses_given_timeout(self):
        impl, device = _impl_with_output("HTTP/1.1 200 OK\r\n\r\n")
        impl.http_get("http://example.com/", timeout=30)
        cmd = device.execute_command.call_args.args[0]
        assert "--max-time 30" in cmd

    def test_propagates_execute_failure(self):
        device = MagicMock()
        device.execute_command.side_effect = RuntimeError("not connected")
        impl = CurlHttpClientImpl(device)

        with pytest.raises(RuntimeError, match="not connected"):
            impl.http_get("http://example.com/")
