"""Step definitions for SD-WAN WAN failover scenarios.

Ported from boardfarm-bdd's SD-WAN step definitions.
Device interaction uses testprotocols capability protocols (via namespaced
composition) and testoperations for multi-step business logic.

Changes from previous sdwan_plugin.operations version:
  - Imports models from testprotocols.models
  - Imports operations from testoperations
  - Resolves devices via device_manager.get_device_by_type / get_devices_by_type
  - Accesses template methods via device.routing, device.netem, device.qoe_browser, etc.
  - Inlines SLO assertions (test-specific, not reusable operations)
  - Reads impairment presets from env config in step-def helpers
"""

from __future__ import annotations

import logging
import time
from collections.abc import Generator
from typing import Any

from vitro.libraries.device_manager import DeviceManager
from vitro.libraries.vitro_config import VitroConfig
from pytest_bdd import given, parsers, then, when

from testprotocols.models.impairment import ImpairmentProfile
from testprotocols.models.qoe import MeasurementSpec, QoEResult
from testprotocols.models.traffic import TrafficSpec

from testprotocols.devices.sdwan import SdwanRouterDevice
from testprotocols.devices.traffic import (
    TrafficControllerDevice,
    IperfTrafficGeneratorDevice,
)
from testprotocols.devices.client import QoeClientDevice

logger = logging.getLogger(__name__)

PAGE_LOAD_SLO_SPEC = MeasurementSpec(
    tool="browser", completion="load", timeout_ms=60000
)

PRODUCTIVITY_URLS = {
    "http": "http://172.16.0.10:8080/",
    "https": "https://172.16.0.10/",
}

# Background-traffic bandwidth tuning.
#   BE_OVERSHOOT_FACTOR scales up the iperf UDP send rate so the actual WAN
#   saturation reaches the scenario's requested level despite the cable_typical
#   preset's ~100 Mbps cap and iperf framing overhead. Scenario bandwidth is
#   divided by this factor when requesting iperf.
#   BE_PREMISE_FLOOR is a minimum-delivery threshold: if iperf reports less
#   than this fraction of the requested bandwidth actually sent, the test
#   premise (contention on the WAN) did not hold and the scenario result is
#   meaningless — fail the step rather than silently pass on an uncontested link.
BE_OVERSHOOT_FACTOR = 0.85
BE_PREMISE_FLOOR = 0.5

APP_CONFIG = {
    "productivity": {
        "measure": "measure_productivity",
        "url": "http://172.16.0.10:8080/",
        "spec": MeasurementSpec(tool="browser", completion="networkidle"),
        "slo_kwargs": {
            "max_ttfb_ms": 200,
            "max_load_time_ms": 15000,
        },
    },
    "streaming": {
        "measure": "measure_streaming",
        "url": "http://172.16.0.11:8081/hls/default/index.m3u8",
        "spec": MeasurementSpec(
            tool="http_client", completion="duration", duration_s=15
        ),
        "slo_kwargs": {
            "max_startup_time_ms": 5000,
            "max_rebuffer_ratio": 0.0,
        },
    },
    "conferencing": {
        "measure": "measure_conferencing",
        "url": "wss://172.16.0.12:8443/room",
        "spec": MeasurementSpec(tool="webrtc", completion="duration", duration_s=10),
        "slo_kwargs": {
            "min_mos": 3.5,
        },
    },
}


# ---------------------------------------------------------------------------
# Step-definition helpers (private)
# ---------------------------------------------------------------------------


def _get_app_config(app_type: str) -> dict[str, Any]:
    """Return the APP_CONFIG entry for the given application type."""
    if app_type not in APP_CONFIG:
        raise ValueError(
            f"Unknown application type {app_type!r}. Supported: {list(APP_CONFIG)}"
        )
    return APP_CONFIG[app_type]


def _get_tc_for_wan(vt_context: Any, wan_link: str) -> Any:
    """Resolve the TrafficController for a logical WAN link name."""
    mapping = {
        "wan1": vt_context.wan1_tc,
        "wan2": vt_context.wan2_tc,
    }
    tc = mapping.get(wan_link)
    if tc is None:
        raise ValueError(
            f"No TrafficController mapped for WAN link {wan_link!r}."
            f" Available: {list(mapping)}"
        )
    return tc


def _apply_preset(netem: Any, preset_name: str, vitro_config: VitroConfig) -> None:
    """Read preset from environment config and apply via netem template."""
    env_config = vitro_config.env_config if hasattr(vitro_config, "env_config") else {}
    presets = env_config.get("environment_def", {}).get("impairment_presets", {})
    if preset_name not in presets:
        raise ValueError(f"Unknown preset {preset_name!r}. Available: {list(presets)}")
    preset = presets[preset_name]
    profile = ImpairmentProfile(
        latency_ms=preset.get("latency_ms", 0),
        jitter_ms=preset.get("jitter_ms", 0),
        loss_percent=preset.get("loss_percent", 0),
        bandwidth_limit_mbps=preset.get("bandwidth_limit_mbps"),
    )
    netem.set_impairment_profile(profile)


def _wait_for_path_switch(
    router: Any, expected_wan: str, timeout_ms: int = 5000, poll_ms: int = 50
) -> float:
    """Poll until router reports expected_wan as active. Returns elapsed ms."""
    start = time.monotonic()
    deadline = start + timeout_ms / 1000
    while time.monotonic() < deadline:
        try:
            actual = router.get_active_wan_interface()
            if actual == expected_wan:
                return (time.monotonic() - start) * 1000
        except (ValueError, AssertionError) as exc:
            logger.debug("get_active_wan_interface transient error: %s", exc)
        time.sleep(poll_ms / 1000)
    actual = router.get_active_wan_interface()
    assert actual == expected_wan, (
        f"Path switch to {expected_wan!r} timed out after {timeout_ms}ms. Active: {actual!r}"
    )
    return float(timeout_ms)


def _wait_for_routing(router: Any, expected_wan: str, timeout_s: int = 30) -> None:
    """Poll until the router has routes and the active path is expected_wan."""
    _wait_for_path_switch(
        router, expected_wan, timeout_ms=timeout_s * 1000, poll_ms=500
    )


def _measure_qoe(
    qoe_browser: Any,
    app_type: str,
    url: str,
    spec: MeasurementSpec | None = None,
) -> QoEResult:
    """Dispatch to the correct qoe_browser measurement method."""
    if app_type == "productivity":
        result: QoEResult = qoe_browser.measure_productivity(url, spec=spec)
        return result
    elif app_type == "streaming":
        result = qoe_browser.measure_streaming(url, spec=spec)
        return result
    elif app_type == "conferencing":
        result = qoe_browser.measure_conferencing(url, spec=spec)
        return result
    else:
        raise ValueError(f"Unknown app_type {app_type!r}")


def _assert_slo(result: QoEResult, app_type: str, **kwargs: Any) -> None:
    """Assert QoE result meets SLO for the given app type."""
    if app_type == "productivity":
        assert result.success, "Productivity measurement failed"
        max_ttfb_ms = kwargs.get("max_ttfb_ms")
        max_load_time_ms = kwargs.get("max_load_time_ms")
        if max_ttfb_ms is not None:
            assert result.ttfb_ms <= max_ttfb_ms, (
                f"TTFB {result.ttfb_ms:.0f}ms exceeds SLO {max_ttfb_ms}ms"
            )
        if max_load_time_ms is not None:
            assert result.load_time_ms <= max_load_time_ms, (
                f"Load time {result.load_time_ms:.0f}ms exceeds SLO {max_load_time_ms}ms"
            )
    elif app_type == "streaming":
        assert result.success, "Streaming measurement failed"
        max_startup_time_ms = kwargs.get("max_startup_time_ms")
        max_rebuffer_ratio = kwargs.get("max_rebuffer_ratio")
        if max_startup_time_ms is not None:
            assert result.startup_time_ms <= max_startup_time_ms, (
                f"Startup {result.startup_time_ms:.0f}ms exceeds SLO {max_startup_time_ms}ms"
            )
        if max_rebuffer_ratio is not None:
            assert result.rebuffer_ratio <= max_rebuffer_ratio, (
                f"Rebuffer ratio {result.rebuffer_ratio:.2f} exceeds SLO {max_rebuffer_ratio}"
            )
    elif app_type == "conferencing":
        assert result.success, "Conferencing measurement failed"
        min_mos = kwargs.get("min_mos", 3.5)
        assert result.mos_score >= min_mos, (
            f"MOS {result.mos_score:.2f} below SLO {min_mos}"
        )
    else:
        raise ValueError(f"Unknown app_type {app_type!r}")


# ---------------------------------------------------------------------------
# Background / preparation
# ---------------------------------------------------------------------------


@given("the SD-WAN appliance is operational with dual WAN connectivity")
def sdwan_appliance_operational(vt_context: Any, device_manager: DeviceManager) -> None:
    """Discover SDWAN devices and verify the router reports at least two WAN interfaces."""
    # device_manager.get_device_by_type expects type[T]; Protocol classes
    # are technically abstract, so suppress the type-abstract complaint
    # — runtime resolution via isinstance is what the registry does.
    sdwan = device_manager.get_device_by_type(SdwanRouterDevice)  # type: ignore[type-abstract]
    tcs = device_manager.get_devices_by_type(TrafficControllerDevice)  # type: ignore[type-abstract]
    qoe = device_manager.get_device_by_type(QoeClientDevice)  # type: ignore[type-abstract]

    wan_statuses = sdwan.routing.get_wan_interface_status()
    assert len(wan_statuses) >= 2, (
        f"Expected dual WAN connectivity; router reports {len(wan_statuses)} WAN interface(s): "
        f"{list(wan_statuses)}"
    )

    vt_context.sdwan = sdwan
    vt_context.wan1_tc = tcs["wan1_tc"]
    vt_context.wan2_tc = tcs["wan2_tc"]
    vt_context.lan_client = qoe
    print(
        f"✓ SD-WAN appliance operational — {len(wan_statuses)} WAN interfaces: {sorted(wan_statuses)}"
    )


@given(
    parsers.parse('the network conditions are set to "{preset_name}" on all WAN links')
)
def network_conditions_set_to_preset(
    vt_context: Any, preset_name: str, vitro_config: VitroConfig
) -> Generator[None, None, None]:
    """Apply a named impairment preset to both WAN traffic controllers.

    Wrapped in ``try/finally`` so that if applying the preset to one WAN
    succeeds and a subsequent alteration raises (e.g. the second
    ``_apply_preset`` fails), the teardown still runs and clears the
    partial impairment left on the first WAN.
    """
    try:
        _apply_preset(vt_context.wan1_tc.netem, preset_name, vitro_config)
        _apply_preset(vt_context.wan2_tc.netem, preset_name, vitro_config)
        print(f'✓ Network conditions set to "{preset_name}" on all WAN links')

        yield

    finally:
        for tc in (vt_context.wan1_tc, vt_context.wan2_tc):
            try:
                tc.netem.clear()
            except Exception as exc:  # noqa: BLE001
                print(f"⚠ Could not clear impairment: {exc}")


# ---------------------------------------------------------------------------
# Single-WAN preparation (actor: network operations)
# ---------------------------------------------------------------------------


@given(
    parsers.parse(
        'the appliance is configured for single-WAN operation on "{active_wan}"'
    )
)
def appliance_configured_single_wan(
    vt_context: Any, active_wan: str
) -> Generator[None, None, None]:
    """Configure single-WAN operation and restore prior state on teardown.

    Single-WAN operation means (a) only one WAN path is available, and
    (b) the SLA probe daemon cannot drive a failover because there is no
    alternative path — leaving it running would cause it to pull the
    default route whenever the single link breaches SLA thresholds,
    producing an outage rather than the graceful-degradation behaviour
    that single-WAN scenarios are meant to verify.

    Observation (``sla_was_active``, ``all_wans``) happens outside the
    ``try`` — if those reads fail nothing has been mutated yet and no
    restore is needed. Every mutation plus ``yield`` sits inside ``try``
    so that ``finally`` restores the testbed even if setup raises
    between mutations (e.g. ``_wait_for_routing`` timing out) or the
    scenario body fails.
    """
    sdwan = vt_context.sdwan
    router = sdwan.routing
    wan_admin = sdwan.wan_admin
    all_wans = list(router.get_wan_interface_status().keys())

    if active_wan not in all_wans:
        raise ValueError(f"Active WAN {active_wan!r} not found. Available: {all_wans}")

    sla_was_active = sdwan.is_sla_monitoring_active
    blocked_wans: list[str] = []

    try:
        if sla_was_active:
            sdwan.stop_sla_monitoring()

        for wan in all_wans:
            try:
                wan_admin.bring_wan_up(wan)
            except Exception:  # noqa: BLE001
                pass
        _wait_for_routing(router, active_wan, timeout_s=30)

        blocked_wans = [w for w in all_wans if w != active_wan]
        for wan in blocked_wans:
            wan_admin.bring_wan_down(wan)

        _wait_for_routing(router, active_wan, timeout_s=15)

        vt_context.active_wan = active_wan
        vt_context.blocked_wans = blocked_wans
        print(
            f"✓ Single-WAN mode: {active_wan} active, blocked: {blocked_wans}"
            f"{' (SLA probe paused)' if sla_was_active else ''}"
        )

        yield

    finally:
        for wan in blocked_wans:
            try:
                wan_admin.bring_wan_up(wan)
            except Exception as exc:  # noqa: BLE001
                print(f"⚠ Could not restore {wan}: {exc}")

        if sla_was_active:
            try:
                sdwan.start_sla_monitoring()
            except Exception as exc:  # noqa: BLE001
                print(f"⚠ Could not restore SLA monitoring: {exc}")


@given(
    parsers.parse(
        'the network conditions on the active WAN link are set to "{preset_name}"'
    )
)
def network_conditions_set_on_active_wan(
    vt_context: Any, preset_name: str, vitro_config: VitroConfig
) -> Generator[None, None, None]:
    """Apply a named impairment preset to only the active WAN link's TC.

    Wrapped in ``try/finally`` so the impairment is always cleared — even
    if ``_apply_preset`` raises partway through or the scenario body
    fails.
    """
    active_wan = vt_context.active_wan
    tc = _get_tc_for_wan(vt_context, active_wan)
    try:
        _apply_preset(tc.netem, preset_name, vitro_config)
        print(f'✓ Network conditions set to "{preset_name}" on {active_wan}')

        yield

    finally:
        try:
            tc.netem.clear()
        except Exception as exc:  # noqa: BLE001
            print(f"⚠ Could not clear impairment on {active_wan}: {exc}")


# ---------------------------------------------------------------------------
# Traffic generator discovery and operations
# ---------------------------------------------------------------------------


@given("traffic generators are available on both sides of the appliance")
def traffic_generators_available(
    vt_context: Any, device_manager: DeviceManager
) -> None:
    """Discover LAN-side and north-side traffic generators and verify both are present."""
    tgs = device_manager.get_devices_by_type(IperfTrafficGeneratorDevice)  # type: ignore[type-abstract]
    required = {"lan_traffic_gen", "north_traffic_gen"}
    missing = required - set(tgs)
    assert not missing, (
        f"Missing required traffic generators: {sorted(missing)}. Available: {sorted(tgs)}"
    )
    vt_context.lan_traffic_gen = tgs["lan_traffic_gen"]
    vt_context.north_traffic_gen = tgs["north_traffic_gen"]
    print(f"✓ Traffic generators available on both sides: {sorted(required)}")


@when(
    parsers.parse(
        "network operations starts {bandwidth:d} Mbps of"
        " best-effort upstream background traffic"
        " through the appliance"
    )
)
def network_ops_starts_upstream_traffic(
    vt_context: Any, bandwidth: int
) -> Generator[None, None, None]:
    """Start a single upstream iperf3 flow from LAN generator to north generator.

    Uses start_traffic directly rather than testoperations.saturate_link
    because saturate_link is bidirectional; UC-SDWAN-06 only needs upstream
    contention, so a unidirectional flow is both sufficient and correct.
    """
    north_ip = vt_context.north_traffic_gen.iperf_generator.server_ip
    spec = TrafficSpec(
        destination=north_ip,
        bandwidth_mbps=bandwidth / BE_OVERSHOOT_FACTOR,
        protocol="udp",
    )
    flow_id = vt_context.lan_traffic_gen.iperf_generator.start_traffic(spec)
    vt_context.upstream_flow_id = flow_id
    vt_context.upstream_requested_mbps = bandwidth
    print(f"→ Started {bandwidth} Mbps BE upstream flow {flow_id} to {north_ip}")

    yield

    try:
        if flow_id in vt_context.lan_traffic_gen.iperf_generator.active_flows:
            vt_context.lan_traffic_gen.iperf_generator.stop_traffic(flow_id)
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ Could not stop upstream flow {flow_id}: {exc}")


@when("network operations stops the upstream background traffic")
def network_ops_stops_upstream_traffic(vt_context: Any) -> None:
    """Stop upstream traffic and verify the contention premise actually held."""
    flow_id = vt_context.upstream_flow_id
    result = vt_context.lan_traffic_gen.iperf_generator.stop_traffic(flow_id)
    vt_context.upstream_traffic_result = result

    requested_mbps = vt_context.upstream_requested_mbps
    floor_mbps = BE_PREMISE_FLOOR * requested_mbps
    assert result.sent_mbps >= floor_mbps, (
        f"Background-traffic premise not met: iperf sent {result.sent_mbps:.1f} Mbps,"
        f" requested {requested_mbps} Mbps (floor {floor_mbps:.1f} Mbps,"
        f" {BE_PREMISE_FLOOR:.0%} of requested)."
        f" WAN was not actually contended — conferencing SLO result is unreliable."
    )

    print(
        f"✓ Upstream background traffic stopped and premise verified"
        f" (sent: {result.sent_mbps:.1f} Mbps ≥ {floor_mbps:.1f} Mbps floor,"
        f" loss: {result.loss_percent:.2f}%)"
    )


# ---------------------------------------------------------------------------
# WAN link status verification
# ---------------------------------------------------------------------------


@given("network operations verifies that both WAN links are in UP state")
@then("network operations verifies that both WAN links are in UP state")
def network_ops_verifies_wan_links_up(vt_context: Any) -> None:
    """Assert both WAN1 and WAN2 are in UP state."""
    router = vt_context.sdwan.routing
    statuses = router.get_wan_interface_status()
    for wan in ("wan1", "wan2"):
        link = statuses.get(wan)
        assert link is not None, f"WAN {wan!r} not found. Available: {list(statuses)}"
        assert link.state == "up", (
            f"WAN {wan!r} expected state 'up' but got {link.state!r}"
        )
    print("✓ Both WAN links are in UP state")


@given(
    parsers.parse(
        'network operations verifies that "{wan_link}" is the active forwarding path'
    )
)
def network_ops_verifies_active_path_given(vt_context: Any, wan_link: str) -> None:
    """Wait for the device to settle on the expected WAN path."""
    router = vt_context.sdwan.routing
    _wait_for_path_switch(router, wan_link, timeout_ms=10_000)
    print(f"✓ {wan_link} is the active forwarding path")


@then(
    parsers.parse(
        'network operations verifies that "{wan_link}" is the active forwarding path'
    )
)
def network_ops_verifies_active_path(vt_context: Any, wan_link: str) -> None:
    """Assert the device is forwarding on the specified WAN link."""
    router = vt_context.sdwan.routing
    active = router.get_active_wan_interface()
    assert active == wan_link, f"Expected active WAN {wan_link!r} but got {active!r}"
    print(f"✓ {wan_link} is the active forwarding path")


# ---------------------------------------------------------------------------
# Application session (actor: remote worker)
# ---------------------------------------------------------------------------


@when(
    parsers.parse(
        'the remote worker starts a "{app_type}" session through the appliance'
    )
)
def remote_worker_starts_session(vt_context: Any, app_type: str) -> None:
    """Start an application session and record the baseline."""
    cfg = _get_app_config(app_type)
    qoe_browser = vt_context.lan_client.qoe_browser
    result = _measure_qoe(qoe_browser, app_type, cfg["url"], spec=cfg.get("spec"))
    vt_context.app_session_baseline = result
    vt_context.app_type = app_type
    vt_context.app_config = cfg
    print(f"✓ {app_type} session started")


@when(
    parsers.parse('the remote worker confirms the "{app_type}" session is responsive')
)
def remote_worker_confirms_responsive(vt_context: Any, app_type: str) -> None:
    """Assert the baseline measurement meets SLOs for this app type."""
    cfg = _get_app_config(app_type)
    result = vt_context.app_session_baseline
    _assert_slo(result, app_type, **cfg["slo_kwargs"])
    print(f"✓ {app_type} session responsive")


@when("the remote worker loads the productivity page through the appliance")
def remote_worker_loads_productivity_page(vt_context: Any) -> None:
    """Measure page-load timing using wait_until='load'."""
    cfg = _get_app_config("productivity")
    qoe_browser = vt_context.lan_client.qoe_browser
    result = qoe_browser.measure_productivity(cfg["url"], spec=PAGE_LOAD_SLO_SPEC)
    vt_context.app_session_baseline = result
    vt_context.app_type = "productivity"
    vt_context.app_config = cfg
    print(
        f"✓ Productivity page loaded"
        f" (TTFB: {result.ttfb_ms}ms, load: {result.load_time_ms}ms,"
        f" success: {result.success})"
    )


@then(
    parsers.parse(
        "the remote worker confirms the productivity"
        " page loads within {max_ttfb:d} ms TTFB"
        " and {max_load_time:d} ms total"
    )
)
def remote_worker_confirms_productivity_slo(
    vt_context: Any, max_ttfb: int, max_load_time: int
) -> None:
    """Assert the productivity baseline meets explicit SLO thresholds."""
    result = vt_context.app_session_baseline
    assert result.success, "Productivity measurement failed"
    assert result.ttfb_ms <= max_ttfb, (
        f"TTFB {result.ttfb_ms:.0f}ms exceeds SLO {max_ttfb}ms"
    )
    assert result.load_time_ms <= max_load_time, (
        f"Load time {result.load_time_ms:.0f}ms exceeds SLO {max_load_time}ms"
    )
    print(
        f"✓ Productivity SLO met:"
        f" TTFB {result.ttfb_ms:.0f}ms ≤ {max_ttfb}ms,"
        f" load {result.load_time_ms:.0f}ms ≤ {max_load_time}ms"
    )


@when(
    parsers.parse(
        'the remote worker starts a "{app_type}" session'
        ' over "{scheme}" through the appliance'
    )
)
def remote_worker_starts_session_over_scheme(
    vt_context: Any, app_type: str, scheme: str
) -> None:
    """Start an application session using a scheme-specific URL."""
    cfg = _get_app_config(app_type)
    url = PRODUCTIVITY_URLS.get(scheme)
    if url is None:
        raise ValueError(
            f"Unknown scheme {scheme!r}. Supported: {list(PRODUCTIVITY_URLS)}"
        )
    qoe_browser = vt_context.lan_client.qoe_browser
    result = _measure_qoe(qoe_browser, app_type, url, spec=PAGE_LOAD_SLO_SPEC)
    vt_context.app_session_baseline = result
    vt_context.app_type = app_type
    vt_context.app_config = cfg
    print(f"✓ {app_type} session started over {scheme}")


@then(
    parsers.parse(
        'the remote worker confirms the negotiated protocol is "{expected_protocol}"'
    )
)
def remote_worker_confirms_protocol(vt_context: Any, expected_protocol: str) -> None:
    """Assert the negotiated HTTP protocol matches expected."""
    result = vt_context.app_session_baseline
    actual = result.protocol
    assert actual is not None, f"Protocol not reported. Expected: {expected_protocol!r}"
    assert actual == expected_protocol, (
        f"Protocol mismatch: got {actual!r}, expected {expected_protocol!r}"
    )
    print(f"✓ Negotiated protocol is {actual!r}")


@then(
    parsers.parse(
        'the remote worker confirms the "{app_type}"'
        " session remains functional within the continuity SLO"
    )
)
def remote_worker_confirms_session_functional(vt_context: Any, app_type: str) -> None:
    """Re-measure the application and assert the continuity SLO."""
    cfg = _get_app_config(app_type)
    qoe_browser = vt_context.lan_client.qoe_browser
    result = _measure_qoe(qoe_browser, app_type, cfg["url"], spec=cfg.get("spec"))
    _assert_slo(result, app_type, **cfg["slo_kwargs"])
    vt_context.last_qoe_result = result
    print(f"✓ {app_type} session functional within continuity SLO")


# ---------------------------------------------------------------------------
# Application unreachable
# ---------------------------------------------------------------------------


@when("the remote worker navigates to an unreachable application URL")
def remote_worker_navigates_unreachable(vt_context: Any) -> None:
    """Attempt to load a productivity page at an unreachable URL."""
    qoe_browser = vt_context.lan_client.qoe_browser
    result = qoe_browser.measure_productivity("http://192.0.2.1:9999/unreachable")
    vt_context.last_qoe_result = result
    print(f"✓ Navigation to unreachable URL completed (success={result.success})")


@then("the remote worker's browser reports a connection failure")
def remote_worker_browser_reports_failure(vt_context: Any) -> None:
    """Assert the browser reported a connection failure."""
    result = vt_context.last_qoe_result
    assert not result.success, "Expected request to fail, but it succeeded"
    print("✓ Browser reported connection failure as expected")


# ---------------------------------------------------------------------------
# WAN link impairment
# ---------------------------------------------------------------------------


@when(parsers.parse('"{wan_link}" experiences a complete link failure'))
def wan_link_complete_failure(
    vt_context: Any, wan_link: str
) -> Generator[None, None, None]:
    """Inject sustained 100% packet loss on the specified WAN link."""
    tc = _get_tc_for_wan(vt_context, wan_link)
    tc.netem.set_impairment_profile(
        ImpairmentProfile(
            latency_ms=0,
            jitter_ms=0,
            loss_percent=100.0,
            bandwidth_limit_mbps=None,
        ),
    )
    vt_context.failure_start_time = time.monotonic()
    vt_context.impaired_wan = wan_link
    print(f"→ Applied 100% loss to {wan_link} (complete link failure)")

    yield

    try:
        tc.netem.clear()
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ Could not clear impairment on {wan_link}: {exc}")


@when(
    parsers.parse(
        '"{wan_link}" experiences degraded conditions consistent with "{preset_name}"'
    )
)
def wan_link_degraded(
    vt_context: Any,
    wan_link: str,
    preset_name: str,
    vitro_config: VitroConfig,
) -> Generator[None, None, None]:
    """Apply a degradation preset to the specified WAN link."""
    tc = _get_tc_for_wan(vt_context, wan_link)
    _apply_preset(tc.netem, preset_name, vitro_config)
    vt_context.failure_start_time = time.monotonic()
    vt_context.impaired_wan = wan_link
    print(f'→ Applied "{preset_name}" impairment preset to {wan_link}')

    yield

    try:
        tc.netem.clear()
    except Exception as exc:  # noqa: BLE001
        print(f"⚠ Could not clear impairment on {wan_link}: {exc}")


@when(parsers.parse('"{wan_link}" recovers and returns to healthy state'))
def wan_link_recovers(vt_context: Any, wan_link: str) -> None:
    """Clear all impairment on the specified WAN link."""
    tc = _get_tc_for_wan(vt_context, wan_link)
    tc.netem.clear()
    vt_context.recovery_start_time = time.monotonic()
    print(f"→ Cleared impairment on {wan_link}")


# ---------------------------------------------------------------------------
# Failover / failback convergence
# ---------------------------------------------------------------------------


@then(
    parsers.parse(
        "the appliance detects the failure and converges to"
        ' "{expected_wan}" within {max_ms:d} ms'
    )
)
def appliance_converges_within_slo(
    vt_context: Any, expected_wan: str, max_ms: int
) -> None:
    """Wait for the device to switch to expected_wan within SLO."""
    router = vt_context.sdwan.routing
    elapsed_ms = _wait_for_path_switch(router, expected_wan, timeout_ms=max_ms)
    vt_context.convergence_ms = elapsed_ms
    print(f"✓ Convergence to {expected_wan}: {elapsed_ms:.0f}ms (SLO: {max_ms}ms)")


@then(parsers.parse('the appliance steers traffic to "{expected_wan}"'))
def appliance_steers_traffic(vt_context: Any, expected_wan: str) -> None:
    """Wait for the device to steer traffic to expected_wan."""
    router = vt_context.sdwan.routing
    elapsed_ms = _wait_for_path_switch(router, expected_wan, timeout_ms=10_000)
    vt_context.steer_ms = elapsed_ms
    print(f"✓ Appliance steered traffic to {expected_wan} ({elapsed_ms:.0f}ms)")


@then(parsers.parse('the appliance fails back to "{wan_link}" as the preferred path'))
def appliance_fails_back(vt_context: Any, wan_link: str) -> None:
    """Wait for the device to fail back to the preferred WAN link."""
    router = vt_context.sdwan.routing
    elapsed_ms = _wait_for_path_switch(router, wan_link, timeout_ms=30_000)
    vt_context.failback_ms = elapsed_ms
    print(f"✓ Appliance failed back to {wan_link} ({elapsed_ms:.0f}ms)")
