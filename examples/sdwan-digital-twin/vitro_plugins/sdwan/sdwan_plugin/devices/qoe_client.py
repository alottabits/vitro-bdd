"""Playwright QoE measurement client device implementation.

Ported from boardfarm3.devices.playwright_qoe_client.PlaywrightQoEClient.
Uses Playwright/Chromium for page load and conferencing (WebRTC via browser
JavaScript), and stdlib urllib.request for streaming (HLS) measurements.

All remote scripts use only Python stdlib + Playwright — no extra packages
(httpx, websocket, etc.) are required in the Docker container.

Reference: /home/rjvisser/projects/req-tst/boardfarm/boardfarm3/devices/playwright_qoe_client.py
"""

from __future__ import annotations

import json
import logging
import secrets
import textwrap
from argparse import Namespace
from ipaddress import IPv4Address
from typing import Any
from urllib.parse import urlparse, urlunparse

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect

from . import _linux_iface as _iface
from ._connect import close_console, open_console
from .impls.syslog_rsyslog import LinuxSyslogForwardingImpl
from testprotocols.models.qoe import MeasurementSpec, QoEResult

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# MOS calculation — ITU-T G.107 E-model
# ---------------------------------------------------------------------------


def calculate_mos(
    latency_ms: float,
    jitter_ms: float,
    loss_percent: float,
    *,
    ro: float = 93.2,
    ie: float = 0.0,
    bpl: float = 25.1,
    advantage_factor: float = 0.0,
) -> float:
    """Estimate Mean Opinion Score using the ITU-T G.107 E-model.

    Computes an R-Factor from delay/loss impairments and converts to MOS [1.0, 4.5].
    """
    latency_eff = latency_ms + jitter_ms / 2.0

    # Delay impairment (Id)
    h = latency_eff - 177.3
    id_factor = 0.024 * latency_eff + 0.11 * (h if h > 0 else 0.0)

    # Effective equipment impairment (Ie_eff)
    ppl = max(0.0, loss_percent)
    ie_eff = ie + (95.0 - ie) * ppl / (ppl + bpl) if ppl > 0 else ie

    # R-Factor
    r_factor = ro - id_factor - ie_eff + advantage_factor
    r_factor = max(0.0, min(100.0, r_factor))

    if r_factor <= 0:
        return 1.0
    if r_factor >= 100:
        return 4.5
    mos = (
        1.0
        + 0.035 * r_factor
        + r_factor * (r_factor - 60.0) * (100.0 - r_factor) * 7e-6
    )
    return round(max(1.0, min(4.5, mos)), 3)


# ---------------------------------------------------------------------------
# JSON output parser
# ---------------------------------------------------------------------------


def _parse_json_result(raw: str) -> dict[str, Any]:
    """Extract and parse the last JSON object from remote script stdout.

    The raw output may contain command echoes, shell prompts, or log lines.
    We scan for the last ``{`` to tolerate surrounding noise.
    """
    raw = raw.strip()
    idx = raw.rfind("{")
    if idx < 0:
        logger.warning("No JSON object found in QoE script output: %r", raw[:300])
        return {"success": False, "error": "no JSON in output"}
    try:
        return json.loads(raw[idx:])
    except json.JSONDecodeError as exc:
        logger.warning("Failed to parse QoE JSON: %r (%s)", raw[idx : idx + 200], exc)
        return {"success": False, "error": f"json parse error: {exc}"}


# ---------------------------------------------------------------------------
# Remote scripts (executed via python3 on the container)
# ---------------------------------------------------------------------------

_PRODUCTIVITY_SCRIPT = textwrap.dedent("""
    import asyncio
    import json
    import sys
    from urllib.parse import urlparse

    URL = {url_repr}
    WAIT_UNTIL = {wait_until_repr}
    TIMEOUT_MS = {timeout_ms}

    async def main():
        from playwright.async_api import async_playwright

        chromium_args = [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--enable-quic",
        ]
        parsed = urlparse(URL)
        if parsed.scheme == "https":
            port = parsed.port or 443
            chromium_args.append(f"--origin-to-force-quic-on={parsed.hostname}:{port}")

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                args=chromium_args,
            )
            page = await browser.new_page()
            try:
                response = await page.goto(URL, wait_until=WAIT_UNTIL, timeout=TIMEOUT_MS)
                status = response.status if response else 0
                timing = await page.evaluate(
                    \"\"\"() => {
                        const t = window.performance.timing;
                        const nav = window.performance.getEntriesByType('navigation')[0];
                        const ttfb = t.responseStart > 0
                            ? t.responseStart - t.requestStart
                            : null;
                        const load = t.loadEventEnd > 0
                            ? t.loadEventEnd - t.navigationStart
                            : null;
                        return {
                            ttfb_ms: ttfb,
                            load_time_ms: load,
                            protocol: nav ? nav.nextHopProtocol : null
                        };
                    }\"\"\"
                )
                print(json.dumps({
                    "ttfb_ms":      timing.get("ttfb_ms"),
                    "load_time_ms": timing.get("load_time_ms"),
                    "protocol":     timing.get("protocol"),
                    "success":      200 <= status < 400,
                }))
            except Exception as exc:
                print(json.dumps({
                    "ttfb_ms": None, "load_time_ms": None,
                    "protocol": None, "success": False, "error": str(exc),
                }))
            finally:
                await browser.close()

    asyncio.run(main())
""").strip()


_STREAMING_SCRIPT = textwrap.dedent("""
    import json
    import re
    import time
    import urllib.request

    STREAM_URL = {stream_url_repr}
    DURATION_S = {duration_s}


    def _fetch_bytes(url, timeout=30):
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                data = resp.read()
                elapsed = time.monotonic() - t0
                return data, elapsed, resp.status
        except Exception as exc:
            return None, None, str(exc)


    def _resolve(base_url, ref):
        if ref.startswith("http"):
            return ref
        # Same-directory relative: replace last URL path component.
        return base_url.rsplit("/", 1)[0] + "/" + ref


    def _parse_target_duration(content):
        m = re.search(rb"#EXT-X-TARGETDURATION:(\\d+)", content)
        return float(m.group(1)) if m else None


    def _parse_segments(content):
        # Returns a list of (duration_s, segment_uri) pairs in playback order.
        out = []
        pending_duration = None
        for raw in content.decode(errors="replace").splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#EXTINF:"):
                # #EXTINF:<duration>,<title>
                try:
                    pending_duration = float(line[len("#EXTINF:"):].split(",", 1)[0])
                except ValueError:
                    pending_duration = None
            elif not line.startswith("#"):
                if pending_duration is not None:
                    out.append((pending_duration, line))
                    pending_duration = None
        return out


    def _measure_master_or_media(stream_url, manifest):
        # If the manifest is a master playlist, pick the first variant URI.
        text = manifest.decode(errors="replace")
        if "#EXT-X-STREAM-INF" in text:
            for raw in text.splitlines():
                line = raw.strip()
                if line and not line.startswith("#"):
                    return _resolve(stream_url, line)
        return stream_url


    def main():
        wall_t0 = time.monotonic()

        # 1. Fetch master playlist.
        master_data, _master_elapsed, master_status = _fetch_bytes(STREAM_URL)
        if master_data is None:
            print(json.dumps({
                "startup_time_ms": None, "rebuffer_ratio": None,
                "success": False, "error": f"manifest fetch failed: {master_status}",
            }))
            return
        if master_status != 200:
            print(json.dumps({
                "startup_time_ms": None, "rebuffer_ratio": None,
                "success": False, "error": f"manifest HTTP {master_status}",
            }))
            return

        # 2. If master, resolve to a media playlist; otherwise treat as media.
        media_url = _measure_master_or_media(STREAM_URL, master_data)
        if media_url != STREAM_URL:
            media_data, _media_elapsed, media_status = _fetch_bytes(media_url)
            if media_data is None or media_status != 200:
                print(json.dumps({
                    "startup_time_ms": None, "rebuffer_ratio": None,
                    "success": False,
                    "error": f"media playlist fetch failed: {media_status}",
                }))
                return
        else:
            media_data = master_data

        target_duration = _parse_target_duration(media_data)
        segments = _parse_segments(media_data)
        if not segments:
            print(json.dumps({
                "startup_time_ms": None, "rebuffer_ratio": None,
                "success": False, "error": "no segments in playlist",
            }))
            return

        # 3. Startup time = wall time from manifest fetch start until the
        # first segment is fully downloaded (the moment a player would have
        # enough data to start rendering).
        first_dur, first_uri = segments[0]
        first_segment_url = _resolve(media_url, first_uri)
        first_data, first_elapsed, first_status = _fetch_bytes(first_segment_url)
        if first_data is None or first_status != 200:
            print(json.dumps({
                "startup_time_ms": None, "rebuffer_ratio": None,
                "success": False,
                "error": f"first-segment fetch failed: {first_status}",
            }))
            return
        startup_time_ms = (time.monotonic() - wall_t0) * 1000.0

        # 4. Rebuffer ratio: simulate playback for DURATION_S by fetching
        # subsequent segments paced at their declared duration. A stall
        # counts whenever a segment's fetch latency exceeds the playback
        # time still buffered. We track the playhead vs the buffer head.
        playback_clock = 0.0          # virtual wall-clock seconds elapsed
        buffer_head = first_dur       # seconds of media the player can render
        total_stall = 0.0
        seg_idx = 1
        # Loop the segment list if needed to cover DURATION_S of playback.
        while playback_clock < DURATION_S and segments:
            dur, uri = segments[seg_idx % len(segments)]
            seg_idx += 1
            seg_url = _resolve(media_url, uri)
            _data, elapsed, status = _fetch_bytes(seg_url)
            if _data is None or status != 200:
                # Treat fetch failure as a stall for the segment's duration.
                total_stall += dur
                playback_clock += dur
                buffer_head += 0.0
                continue
            # Time-budget check: while the segment was downloading, the
            # player was draining the buffer. If the buffer ran dry before
            # the segment finished, that gap is a stall.
            if elapsed > buffer_head:
                stall = elapsed - buffer_head
                total_stall += stall
                playback_clock += elapsed
                buffer_head = dur  # buffer refilled by the new segment
            else:
                # Fetch completed in time: buffer drained by ``elapsed``,
                # then refilled by ``dur``.
                playback_clock += elapsed
                buffer_head = max(0.0, buffer_head - elapsed) + dur
            # Safety: cap loop iterations even if segments are very short.
            if seg_idx > len(segments) * 50:
                break

        # Avoid div-by-zero if DURATION_S was 0 or no playback happened.
        denom = max(playback_clock, 0.001)
        rebuffer_ratio = total_stall / denom if denom > 0 else 0.0

        print(json.dumps({
            "startup_time_ms": startup_time_ms,
            "rebuffer_ratio": rebuffer_ratio,
            "success": True,
            "segments_played": seg_idx,
            "total_stall_s": total_stall,
            "playback_clock_s": playback_clock,
            "target_duration_s": target_duration,
        }))


    main()
""").strip()


_CONFERENCING_SCRIPT = textwrap.dedent("""
    import asyncio
    import json
    import ssl
    import urllib.request
    from urllib.parse import urlparse

    SESSION_URL = {session_url_repr}
    DURATION_S  = {duration_s}


    def _fetch_server_stats(session_url):
        # Conf-server exposes /stats/<session_id> on the same host:port as the
        # WSS signalling endpoint. The server tracks InboundRTPStreamStats
        # (packets_sent / packets_lost / jitter_ms) from the receiver's view —
        # no dependency on RTCP RR arriving back at the browser.
        parsed = urlparse(session_url)
        host = parsed.hostname or ""
        port = parsed.port or 443
        path = parsed.path.lstrip("/")
        if not host or not path:
            return None
        stats_url = f"https://{host}:{port}/stats/{path}"
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        try:
            with urllib.request.urlopen(stats_url, timeout=5, context=ctx) as resp:
                return json.loads(resp.read())
        except Exception:
            return None


    async def _run_browser_session():
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--enable-quic",
                    "--use-fake-ui-for-media-stream",
                    "--use-fake-device-for-media-stream",
                    "--disable-features=ChromeRootStoreUsed",
                    # Testbed uses a self-signed CA that may not be discovered
                    # consistently across Playwright/Chromium versions; this is
                    # a safe override in a closed digital-twin environment.
                    "--ignore-certificate-errors",
                ],
            )
            page = await browser.new_page()
            # 30s WS-connect budget + DURATION_S measurement + 15s buffer.
            page.set_default_timeout((DURATION_S + 45) * 1000)
            try:
                return await page.evaluate(
                    \"\"\"async ([sessionUrl, durationS]) => {
                        return new Promise(async (resolve) => {
                            const ws = new WebSocket(sessionUrl);
                            let pc = null;
                            let resolved = false;

                            function finish(result) {
                                if (!resolved) {
                                    resolved = true;
                                    if (pc) pc.close();
                                    if (ws.readyState === WebSocket.OPEN) ws.close();
                                    resolve(result);
                                }
                            }

                            // WS connect window: in some test-framework
                            // invocations the chromium process is slow to set
                            // up the underlying TLS+TCP — give it real headroom.
                            const timeout = setTimeout(() => {
                                finish({session_ok: false, error: "connection timeout"});
                            }, 30000);

                            ws.onopen = async () => {
                                clearTimeout(timeout);
                                pc = new RTCPeerConnection({iceServers: []});

                                const ctx = new AudioContext();
                                const osc = ctx.createOscillator();
                                const dst = ctx.createMediaStreamDestination();
                                osc.connect(dst);
                                osc.start();
                                dst.stream.getTracks().forEach(t => pc.addTrack(t, dst.stream));

                                pc.onicecandidate = (e) => {
                                    if (e.candidate && ws.readyState === WebSocket.OPEN) {
                                        ws.send(JSON.stringify({type: "candidate", candidate: e.candidate}));
                                    }
                                };

                                const offer = await pc.createOffer();
                                await pc.setLocalDescription(offer);
                                ws.send(JSON.stringify({type: "offer", sdp: offer.sdp}));
                            };

                            ws.onmessage = async (evt) => {
                                const msg = JSON.parse(evt.data);
                                if (msg.type === "answer") {
                                    await pc.setRemoteDescription(
                                        new RTCSessionDescription({type: "answer", sdp: msg.sdp})
                                    );
                                    // Poll getStats periodically: ICE-RTT and
                                    // remote-inbound-rtp values populate at
                                    // different times, sometimes well into the
                                    // session. Take the most-recent non-null
                                    // value for each metric.
                                    let rttMs = null, iceRttMs = null, jitterMs = null;
                                    let lossAbs = null, sent = null;
                                    const POLL_MS = 1000;
                                    const totalMs = durationS * 1000;
                                    const t0 = performance.now();
                                    const sample = async () => {
                                        try {
                                            const sr = await pc.getStats();
                                            sr.forEach(s => {
                                                if (s.type === "remote-inbound-rtp") {
                                                    if (s.roundTripTime != null) rttMs = s.roundTripTime * 1000;
                                                    if (s.jitter != null) jitterMs = s.jitter * 1000;
                                                    if (s.packetsLost != null) lossAbs = s.packetsLost;
                                                }
                                                if (s.type === "candidate-pair" && s.state === "succeeded") {
                                                    if (s.currentRoundTripTime != null) iceRttMs = s.currentRoundTripTime * 1000;
                                                }
                                                if (s.type === "outbound-rtp") {
                                                    if (s.packetsSent != null) sent = s.packetsSent;
                                                }
                                            });
                                        } catch (e) { /* one poll failure is non-fatal */ }
                                    };
                                    const poller = setInterval(sample, POLL_MS);
                                    setTimeout(async () => {
                                        clearInterval(poller);
                                        await sample();  // final read
                                        // Loss only when measurable; never
                                        // fabricate 0.
                                        let lossPct = null;
                                        if (sent != null && lossAbs != null && sent > 0) {
                                            lossPct = (lossAbs / (sent + lossAbs)) * 100;
                                        }
                                        finish({
                                            session_ok: sent != null && sent > 0,
                                            rr_rtt_ms: rttMs,
                                            ice_rtt_ms: iceRttMs,
                                            jitter_ms: jitterMs,
                                            packet_loss_pct: lossPct,
                                            packets_sent: sent,
                                            elapsed_ms: performance.now() - t0,
                                        });
                                    }, totalMs);
                                } else if (msg.type === "candidate" && pc) {
                                    await pc.addIceCandidate(msg.candidate).catch(() => {});
                                }
                            };

                            ws.onerror = (e) => finish({session_ok: false, error: "websocket error"});
                        });
                    }\"\"\",
                    [SESSION_URL, DURATION_S],
                )
            except Exception as exc:
                return {"session_ok": False, "error": str(exc)}
            finally:
                await browser.close()


    def _emit(browser_stats, server_stats):
        # Server-side stats (InboundRTPStreamStats) are authoritative for jitter
        # and loss because they're measured at the receiver and don't depend on
        # RTCP RR reaching the browser. RTT prefers server RR-RTT, falls back to
        # browser RR-RTT, then ICE-RTT.
        b = browser_stats or {}
        s = server_stats or {}

        rtt_ms = None
        rtt_src = None
        if s.get("round_trip_time_ms"):
            rtt_ms, rtt_src = s["round_trip_time_ms"], "server_rr"
        elif b.get("rr_rtt_ms"):
            rtt_ms, rtt_src = b["rr_rtt_ms"], "browser_rr"
        elif b.get("ice_rtt_ms"):
            rtt_ms, rtt_src = b["ice_rtt_ms"], "ice"

        jitter_ms = None
        jitter_src = None
        if s.get("jitter_ms") and s["jitter_ms"] > 0:
            jitter_ms, jitter_src = s["jitter_ms"], "server"
        elif b.get("jitter_ms") is not None:
            jitter_ms, jitter_src = b["jitter_ms"], "browser"

        loss_pct = None
        loss_src = None
        s_sent = s.get("packets_sent") or 0
        s_lost = s.get("packets_lost") or 0
        if s_sent > 0:
            loss_pct = (s_lost / (s_sent + s_lost)) * 100.0
            loss_src = "server"
        elif b.get("packet_loss_pct") is not None:
            loss_pct = b["packet_loss_pct"]
            loss_src = "browser"

        # Success requires that THIS measurement's browser session reached the
        # AUDIO-FLOWING state. /stats alone is not enough — server can hold
        # state from prior sessions on the same path; without browser
        # confirmation we cannot tell stale from fresh.
        session_ok = bool(b.get("session_ok"))
        have_metric = any(x is not None for x in (rtt_ms, jitter_ms, loss_pct))

        print(json.dumps({
            "success": session_ok and have_metric,
            "latency_ms": (rtt_ms / 2.0) if rtt_ms is not None else None,
            "jitter_ms": jitter_ms,
            "packet_loss_pct": loss_pct,
            "rtt_source": rtt_src,
            "jitter_source": jitter_src,
            "loss_source": loss_src,
            "server_stats_available": bool(server_stats),
            "browser_session_ok": session_ok,
            "error": b.get("error"),
        }))


    async def main():
        browser_stats = await _run_browser_session()
        # Conf-server keeps the session struct in memory after the WebSocket
        # closes; safe to fetch /stats/<id> after the browser session ends.
        server_stats = _fetch_server_stats(SESSION_URL)
        _emit(browser_stats, server_stats)


    asyncio.run(main())
""").strip()


_OUTBOUND_CONN_SCRIPT = textwrap.dedent("""
    import json
    import socket

    HOST    = {host_repr}
    PORT    = {port}
    TIMEOUT = {timeout_s}

    try:
        s = socket.create_connection((HOST, PORT), timeout=TIMEOUT)
        s.close()
        print(json.dumps({"connected": True}))
    except Exception as exc:
        print(json.dumps({"connected": False, "error": str(exc)}))
""").strip()


_HTTP_TIMING_SCRIPT = textwrap.dedent("""
    import json
    import time
    import urllib.request

    URL = {url_repr}
    TIMEOUT = {timeout_s}

    try:
        t0 = time.monotonic()
        req = urllib.request.Request(URL)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            first_byte = time.monotonic()
            resp.read()
            done = time.monotonic()
            status = resp.status
            print(json.dumps({
                "ttfb_ms": round((first_byte - t0) * 1000, 1),
                "load_time_ms": round((done - t0) * 1000, 1),
                "success": 200 <= status < 400,
            }))
    except Exception as exc:
        print(json.dumps({
            "ttfb_ms": None,
            "load_time_ms": None,
            "success": False,
            "error": str(exc),
        }))
""").strip()


class PlaywrightQoeClient(VitroDevice):
    """QoE measurement client using Playwright on a remote Linux container.

    Config expects:
        simulated_ip: LAN-side IP for traffic sourcing
    """

    device_type = "linux_qoe_client"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._simulated_ip = config.get("simulated_ip", "")
        self.qoe_browser = self._QoeBrowserImpl(self)
        # QoeClientDevice archetype additionally requires ip_interface,
        # dhcp_client, and syslog. Wrapped over the testbed-local helpers.
        self.ip_interface = self._IpInterfaceImpl(self)
        self.dhcp_client = self._DhcpClientImpl(self)
        self.syslog = LinuxSyslogForwardingImpl(self)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def ip_address(self) -> str:
        """LAN-side IP address on the simulated network."""
        return self._simulated_ip

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Connect and verify Playwright/Chromium is available."""
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        self.execute_command("which chromium || which chromium-browser", timeout=10)
        logger.info("%s booted successfully", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        """Ensure CA cert is trusted and browser context is ready."""
        # Update CA certificates if testbed CA is present
        self.execute_command("update-ca-certificates 2>/dev/null || true", timeout=15)
        logger.info("%s configured", self.device_name)

    def close(self) -> None:
        """Disconnect."""
        close_console(self._console)
        self._console = None

    # ------------------------------------------------------------------
    # Connectivity + interface helpers (called by inner classes)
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

    # ------------------------------------------------------------------
    # Core measurement dispatch (top-level on the device)
    # ------------------------------------------------------------------

    def measure(self, url: str, spec: MeasurementSpec) -> QoEResult:
        """Perform a QoE measurement by dispatching on ``spec.tool``.

        Supported tools:
          - ``"browser"``      -- Playwright page load (default)
          - ``"http_client"``  -- HTTP timing or duration-based streaming
          - ``"webrtc"``       -- Playwright WebRTC conferencing
          - ``"tcp_probe"``    -- TCP connection check
        """
        tool = spec.tool or "browser"
        if tool == "browser":
            return self._measure_browser(url, spec)
        if tool == "http_client":
            return self._measure_http_client(url, spec)
        if tool == "webrtc":
            return self._measure_webrtc(url, spec)
        if tool == "tcp_probe":
            return self._measure_tcp_probe(url, spec)
        # Default to browser for unknown tools
        logger.warning("Unknown tool %r, defaulting to browser", tool)
        return self._measure_browser(url, spec)

    def _measure_browser(self, url: str, spec: MeasurementSpec) -> QoEResult:
        """Browser measurement via async Playwright (productivity page-load)."""
        logger.info(
            "%s: _measure_browser(url=%r, completion=%r, timeout_ms=%d)",
            self.device_name,
            url,
            spec.completion,
            spec.timeout_ms,
        )
        script = (
            _PRODUCTIVITY_SCRIPT.replace("{url_repr}", repr(url))
            .replace("{wait_until_repr}", repr(spec.completion))
            .replace("{timeout_ms}", str(spec.timeout_ms))
        )
        raw = self._run_script(script, timeout=60)
        data = _parse_json_result(raw)
        return QoEResult(
            ttfb_ms=data.get("ttfb_ms"),
            load_time_ms=data.get("load_time_ms"),
            protocol=data.get("protocol"),
            success=bool(data.get("success", False)),
        )

    def _measure_http_client(self, url: str, spec: MeasurementSpec) -> QoEResult:
        """Lightweight HTTP timing via urllib (no browser).

        If ``spec.completion == "duration"``, delegates to streaming measurement.
        Otherwise runs a single HTTP request timing script.
        """
        if spec.completion == "duration":
            return self._measure_streaming_internal(url, spec)
        logger.info(
            "%s: _measure_http_client(url=%r, timeout_ms=%d)",
            self.device_name,
            url,
            spec.timeout_ms,
        )
        timeout_s = spec.timeout_ms / 1000
        script = _HTTP_TIMING_SCRIPT.replace("{url_repr}", repr(url)).replace(
            "{timeout_s}", str(timeout_s)
        )
        raw = self._run_script(script, timeout=int(timeout_s) + 30)
        data = _parse_json_result(raw)
        return QoEResult(
            ttfb_ms=data.get("ttfb_ms"),
            load_time_ms=data.get("load_time_ms"),
            success=bool(data.get("success", False)),
        )

    def _measure_streaming_internal(self, url: str, spec: MeasurementSpec) -> QoEResult:
        """Streaming (HLS) measurement via urllib."""
        duration_s = spec.duration_s or 30
        logger.info(
            "%s: _measure_streaming_internal(url=%r, duration_s=%d)",
            self.device_name,
            url,
            duration_s,
        )
        script = _STREAMING_SCRIPT.replace("{stream_url_repr}", repr(url)).replace(
            "{duration_s}", str(duration_s)
        )
        raw = self._run_script(script, timeout=duration_s + 90)
        data = _parse_json_result(raw)
        return QoEResult(
            startup_time_ms=data.get("startup_time_ms"),
            rebuffer_ratio=data.get("rebuffer_ratio"),
            success=bool(data.get("success", False)),
        )

    def _measure_webrtc(self, url: str, spec: MeasurementSpec) -> QoEResult:
        """WebRTC conferencing measurement via Playwright + conf-server stats endpoint.

        Browser-side ``getStats()`` alone is unreliable when the remote peer
        doesn't return RTCP RR within the test window. The script in
        ``_CONFERENCING_SCRIPT`` additionally fetches the conf-server's
        ``/stats/<session_id>`` endpoint, which the server populates from its
        own ``InboundRTPStreamStats`` (jitter / loss measured at the receiver),
        and merges the two views — preferring server-side values for jitter
        and loss, browser-side ICE-RTT as the latency fallback.
        """
        duration_s = spec.duration_s or 60
        # Uniquify the session_id per measurement so the conf-server can never
        # serve us stale stats from a previous run with the same URL. The
        # conf-server treats whatever path component the WS request lands on
        # as the session id, and exposes /stats/<session_id> by the same name.
        parsed = urlparse(url)
        session_path = (parsed.path or "/room").rstrip("/")
        unique_url = urlunparse(
            parsed._replace(path=f"{session_path}-{secrets.token_hex(4)}")
        )
        logger.info(
            "%s: _measure_webrtc(url=%r, duration_s=%d)",
            self.device_name,
            unique_url,
            duration_s,
        )
        script = _CONFERENCING_SCRIPT.replace(
            "{session_url_repr}", repr(unique_url)
        ).replace("{duration_s}", str(duration_s))
        raw = self._run_script(script, timeout=duration_s + 60)
        data = _parse_json_result(raw)
        latency = data.get("latency_ms")
        jitter = data.get("jitter_ms")
        loss = data.get("packet_loss_pct")
        mos: float | None = None
        if latency is not None and jitter is not None and loss is not None:
            mos = calculate_mos(latency, jitter, loss)
        logger.info(
            "%s: webrtc result success=%s latency=%s jitter=%s loss=%s "
            "[rtt_src=%s jitter_src=%s loss_src=%s server_stats=%s]",
            self.device_name,
            data.get("success"),
            latency,
            jitter,
            loss,
            data.get("rtt_source"),
            data.get("jitter_source"),
            data.get("loss_source"),
            data.get("server_stats_available"),
        )
        return QoEResult(
            latency_ms=latency,
            jitter_ms=jitter,
            packet_loss_pct=loss,
            mos_score=mos,
            success=bool(data.get("success", False)),
        )

    def _measure_tcp_probe(self, url: str, spec: MeasurementSpec) -> QoEResult:
        """TCP connection probe -- delegates to attempt_outbound_connection."""
        parsed = urlparse(url)
        host = parsed.hostname or url
        port = parsed.port or 80
        timeout_s = spec.timeout_ms / 1000
        connected = self.attempt_outbound_connection(host, port, timeout_s=timeout_s)
        return QoEResult(success=connected)

    def attempt_outbound_connection(
        self,
        host: str,
        port: int,
        *,
        timeout_s: float = 5.0,
    ) -> bool:
        """Attempt a TCP connection from the container to *host*:*port*.

        Uses Python's ``socket.create_connection()`` on the remote device so that
        traffic traverses the simulated network.
        """
        logger.info(
            "%s: attempt_outbound_connection(host=%r, port=%d, timeout_s=%.1f)",
            self.device_name,
            host,
            port,
            timeout_s,
        )
        script = (
            _OUTBOUND_CONN_SCRIPT.replace("{host_repr}", repr(host))
            .replace("{port}", str(port))
            .replace("{timeout_s}", str(timeout_s))
        )
        raw = self._run_script(script, timeout=int(timeout_s) + 10)
        data = _parse_json_result(raw)
        return bool(data.get("connected", False))

    # ------------------------------------------------------------------
    # Internal helpers (top-level on the device)
    # ------------------------------------------------------------------

    _B64_CHUNK_SIZE = 300

    def _run_script(self, script: str, timeout: int = 60) -> str:
        """Execute a Python script on the remote device and return output.

        Uses base64 encoding with chunked printf to avoid pexpect echo-match
        issues with multi-line heredocs. Each chunk is a single-line command.
        Ported from boardfarm3's PlaywrightQoEClient._run_script().
        """
        import base64

        encoded = base64.b64encode(script.encode()).decode()

        self.execute_command("rm -f /tmp/_qoe_encoded.b64 /tmp/_qoe_script.py")
        for i in range(0, len(encoded), self._B64_CHUNK_SIZE):
            chunk = encoded[i : i + self._B64_CHUNK_SIZE]
            self.execute_command(f"printf '%s' '{chunk}' >> /tmp/_qoe_encoded.b64")

        self.execute_command("base64 -d /tmp/_qoe_encoded.b64 > /tmp/_qoe_script.py")
        return self.execute_command("python3 /tmp/_qoe_script.py", timeout=timeout)

    # ------------------------------------------------------------------
    # QoeBrowser template implementation (inner class)
    # ------------------------------------------------------------------

    class _QoeBrowserImpl:
        """Concrete QoeBrowser template compiled against PlaywrightQoeClient.

        Delegates all operations to the parent device's top-level methods.
        """

        def __init__(self, device: "PlaywrightQoeClient") -> None:
            self._device = device

        def measure(self, url: str, spec: MeasurementSpec) -> QoEResult:
            """Run a QoE measurement by dispatching on spec.tool."""
            return self._device.measure(url, spec)

        def measure_productivity(
            self,
            url: str,
            *,
            spec: MeasurementSpec | None = None,
            scenario: str = "page_load",
            wait_until: str = "networkidle",
            timeout_ms: int = 30000,
        ) -> QoEResult:
            """Measure page load using Playwright."""
            if spec is None:
                spec = MeasurementSpec(
                    tool="browser",
                    completion=wait_until,
                    timeout_ms=timeout_ms,
                )
            return self._device.measure(url, spec)

        def measure_streaming(
            self,
            stream_url: str,
            *,
            spec: MeasurementSpec | None = None,
            duration_s: int = 30,
        ) -> QoEResult:
            """Measure streaming QoE via stdlib urllib (HLS manifest + segments)."""
            if spec is None:
                spec = MeasurementSpec(
                    tool="http_client",
                    completion="duration",
                    duration_s=duration_s,
                    timeout_ms=(duration_s + 90) * 1000,
                )
            return self._device.measure(stream_url, spec)

        def measure_conferencing(
            self,
            session_url: str,
            *,
            spec: MeasurementSpec | None = None,
            duration_s: int = 60,
        ) -> QoEResult:
            """Measure conferencing QoE via Playwright WebRTC."""
            if spec is None:
                spec = MeasurementSpec(
                    tool="webrtc",
                    completion="duration",
                    duration_s=duration_s,
                    timeout_ms=(duration_s + 30) * 1000,
                )
            return self._device.measure(session_url, spec)

        def attempt_outbound_connection(
            self,
            host: str,
            port: int,
            *,
            timeout_s: float = 5.0,
        ) -> bool:
            """Attempt a TCP connection to host:port and return True if successful."""
            return self._device.attempt_outbound_connection(
                host,
                port,
                timeout_s=timeout_s,
            )

    # ------------------------------------------------------------------
    # IpInterface capability — required by QoeClientDevice archetype.
    # ------------------------------------------------------------------

    class _IpInterfaceImpl:
        """IpInterface capability over the substrate's native methods."""

        def __init__(self, device: "PlaywrightQoeClient") -> None:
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

    # ------------------------------------------------------------------
    # DhcpClient capability — required by QoeClientDevice archetype.
    # ------------------------------------------------------------------

    class _DhcpClientImpl:
        """DhcpClient capability over the substrate's native methods."""

        def __init__(self, device: "PlaywrightQoeClient") -> None:
            self._device = device

        def release_dhcp(self, interface: str) -> None:
            self._device.release_dhcp(interface)

        def renew_dhcp(self, interface: str) -> None:
            self._device.renew_dhcp(interface)

        def release_ipv6(self, interface: str, stateless: bool = False) -> None:
            self._device.release_ipv6(interface, stateless)

        def renew_ipv6(self, interface: str, stateless: bool = False) -> None:
            self._device.renew_ipv6(interface, stateless)
