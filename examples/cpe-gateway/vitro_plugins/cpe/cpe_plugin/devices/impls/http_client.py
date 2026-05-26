"""HTTP client capability implementation backed by ``curl`` on the device.

Satisfies ``testprotocols.http_client.HttpClient`` for the Linux-substrate
containers (WanServer / LanClient) and the CPE driver.
"""

from __future__ import annotations

from ipaddress import IPv4Address
from typing import TYPE_CHECKING

from testprotocols.models.networking import HTTPResult

if TYPE_CHECKING:
    from typing import Any


class CurlHttpClientImpl:
    """HttpClient implementation that shells out to ``curl`` on the device."""

    def __init__(self, device: Any) -> None:  # noqa: ANN401
        self._device = device

    def curl(
        self,
        url: str | IPv4Address,
        protocol: str,
        port: str | int | None = None,
        options: str = "",
    ) -> bool:
        """Execute ``curl`` against *url* and return whether the request succeeded.

        Reachability is interpreted as "the request produced any HTTP
        response" — equivalent to ``curl -s -o /dev/null --max-time 5``
        returning exit code 0. *protocol* and *port* are folded into the
        target URL when supplied.
        """
        target = self._build_url(url, protocol, port)
        cmd = (
            f'(curl -s -o /dev/null -w "HTTP_CODE=%{{http_code}}\\n" '
            f"--max-time 5 {options} {target})"
        )
        output = self._device.execute_command(cmd)
        code = self._extract_http_code(output)
        return code != 0

    def http_get(
        self,
        url: str,
        timeout: int = 20,
        options: str = "",
    ) -> HTTPResult:
        """Issue an HTTP GET and return a parsed :class:`HTTPResult`.

        Captures response headers (``curl -i``) so :class:`HTTPResult` can
        parse the status line; *timeout* bounds total transfer time.
        """
        cmd = f"curl -s -i --max-time {timeout} {options} {url}"
        response = self._device.execute_command(cmd)
        return HTTPResult(response)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_url(
        url: str | IPv4Address,
        protocol: str,
        port: str | int | None,
    ) -> str:
        url_s = str(url)
        if "://" in url_s:
            return url_s
        scheme = protocol if protocol in ("http", "https") else "http"
        host = url_s
        return (
            f"{scheme}://{host}:{port}/" if port is not None else f"{scheme}://{host}/"
        )

    @staticmethod
    def _extract_http_code(output: str) -> int:
        for token in output.split():
            if token.startswith("HTTP_CODE="):
                try:
                    return int(token.split("=", 1)[1])
                except ValueError:
                    return 0
        return 0
