"""Unit tests for the SD-WAN step definitions.

Each step is exercised for both assessment outcomes (statement true → step
passes; statement false → step raises). Yielding steps additionally have
teardown coverage (fires, idempotent, swallows errors).

Devices are mocked with ``MagicMock``; ``testprotocols`` model classes are
substituted by ``SimpleNamespace`` look-alikes since the steps only access
attributes by name.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from step_defs.sdwan_steps import (
    APP_CONFIG,
    BE_OVERSHOOT_FACTOR,
    BE_PREMISE_FLOOR,
    PRODUCTIVITY_URLS,
    _apply_preset,
    _assert_slo,
    _get_app_config,
    _get_tc_for_wan,
    _measure_qoe,
    _wait_for_path_switch,
    appliance_configured_single_wan,
    appliance_converges_within_slo,
    appliance_fails_back,
    appliance_steers_traffic,
    network_conditions_set_on_active_wan,
    network_conditions_set_to_preset,
    network_ops_starts_upstream_traffic,
    network_ops_stops_upstream_traffic,
    network_ops_verifies_active_path,
    network_ops_verifies_active_path_given,
    network_ops_verifies_wan_links_up,
    remote_worker_browser_reports_failure,
    remote_worker_confirms_productivity_slo,
    remote_worker_confirms_protocol,
    remote_worker_confirms_responsive,
    remote_worker_confirms_session_functional,
    remote_worker_loads_productivity_page,
    remote_worker_navigates_unreachable,
    remote_worker_starts_session,
    remote_worker_starts_session_over_scheme,
    sdwan_appliance_operational,
    traffic_generators_available,
    wan_link_complete_failure,
    wan_link_degraded,
    wan_link_recovers,
)

from ..conftest import make_qoe_result, make_traffic_result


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


class TestGetAppConfig:
    """Unit tests for ``_get_app_config``."""

    @pytest.mark.parametrize("app_type", ["productivity", "streaming", "conferencing"])
    def test_known_app_type_returns_config(self, app_type: str) -> None:
        cfg = _get_app_config(app_type)
        assert cfg is APP_CONFIG[app_type]

    def test_unknown_app_type_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown application type"):
            _get_app_config("gaming")


class TestGetTcForWan:
    """Unit tests for ``_get_tc_for_wan``."""

    def test_known_wan_returns_tc(self, context_with_devices: SimpleNamespace) -> None:
        tc = _get_tc_for_wan(context_with_devices, "wan1")
        assert tc is context_with_devices.wan1_tc

    def test_unknown_wan_raises(self, context_with_devices: SimpleNamespace) -> None:
        with pytest.raises(ValueError, match="No TrafficController"):
            _get_tc_for_wan(context_with_devices, "wan99")


class TestApplyPreset:
    """Unit tests for ``_apply_preset``."""

    def test_known_preset_calls_set_impairment_profile(
        self, vitro_config: SimpleNamespace
    ) -> None:
        netem = MagicMock()
        _apply_preset(netem, "4g_mobile", vitro_config)
        netem.set_impairment_profile.assert_called_once()
        profile = netem.set_impairment_profile.call_args.args[0]
        assert profile.latency_ms == 80
        assert profile.jitter_ms == 30
        assert profile.loss_percent == 1
        assert profile.bandwidth_limit_mbps == 20

    def test_unknown_preset_raises(self, vitro_config: SimpleNamespace) -> None:
        netem = MagicMock()
        with pytest.raises(ValueError, match="Unknown preset"):
            _apply_preset(netem, "nonexistent", vitro_config)
        netem.set_impairment_profile.assert_not_called()


class TestWaitForPathSwitch:
    """Unit tests for ``_wait_for_path_switch``."""

    def test_returns_elapsed_when_already_active(self) -> None:
        router = MagicMock()
        router.get_active_wan_interface.return_value = "wan2"
        elapsed = _wait_for_path_switch(router, "wan2", timeout_ms=1000)
        assert elapsed >= 0

    def test_times_out_when_path_never_switches(self, fast_time: None) -> None:
        router = MagicMock()
        router.get_active_wan_interface.return_value = "wan1"
        with pytest.raises(AssertionError, match="Path switch.*timed out"):
            _wait_for_path_switch(router, "wan2", timeout_ms=500)

    def test_swallows_transient_errors_and_eventually_asserts(
        self, fast_time: None
    ) -> None:
        router = MagicMock()
        # First call raises a transient ValueError that the loop must swallow;
        # all subsequent calls return a non-matching value so the function
        # eventually times out and fires the assertion. Using a callable
        # side_effect keeps the supply unlimited regardless of how many poll
        # iterations run before the deadline.
        first_call = [True]

        def _interface(*_args: Any, **_kwargs: Any) -> str:
            if first_call[0]:
                first_call[0] = False
                raise ValueError("router not ready")
            return "wan1"

        router.get_active_wan_interface.side_effect = _interface
        with pytest.raises(AssertionError, match="Path switch"):
            _wait_for_path_switch(router, "wan2", timeout_ms=300)


class TestMeasureQoe:
    """Unit tests for ``_measure_qoe``."""

    @pytest.mark.parametrize(
        "app_type, method",
        [
            ("productivity", "measure_productivity"),
            ("streaming", "measure_streaming"),
            ("conferencing", "measure_conferencing"),
        ],
    )
    def test_dispatches_to_correct_method(self, app_type: str, method: str) -> None:
        qoe_browser = MagicMock()
        getattr(qoe_browser, method).return_value = "result"
        out = _measure_qoe(qoe_browser, app_type, "http://x/", spec=None)
        getattr(qoe_browser, method).assert_called_once_with("http://x/", spec=None)
        assert out == "result"

    def test_unknown_app_type_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown app_type"):
            _measure_qoe(MagicMock(), "gaming", "http://x/")


class TestAssertSlo:
    """Unit tests for ``_assert_slo`` (per-app SLO assertion)."""

    def test_productivity_meets_slo(self) -> None:
        result = make_qoe_result(ttfb_ms=100, load_time_ms=2000)
        _assert_slo(result, "productivity", max_ttfb_ms=200, max_load_time_ms=3000)

    def test_productivity_ttfb_violation_raises(self) -> None:
        result = make_qoe_result(ttfb_ms=500, load_time_ms=2000)
        with pytest.raises(AssertionError, match="TTFB"):
            _assert_slo(result, "productivity", max_ttfb_ms=200, max_load_time_ms=3000)

    def test_productivity_load_violation_raises(self) -> None:
        result = make_qoe_result(ttfb_ms=100, load_time_ms=10000)
        with pytest.raises(AssertionError, match="Load time"):
            _assert_slo(result, "productivity", max_ttfb_ms=200, max_load_time_ms=3000)

    def test_productivity_failure_propagates(self) -> None:
        result = make_qoe_result(success=False)
        with pytest.raises(AssertionError, match="Productivity measurement failed"):
            _assert_slo(result, "productivity", max_ttfb_ms=200)

    def test_streaming_meets_slo(self) -> None:
        result = make_qoe_result(startup_time_ms=2000, rebuffer_ratio=0.0)
        _assert_slo(
            result,
            "streaming",
            max_startup_time_ms=5000,
            max_rebuffer_ratio=0.0,
        )

    def test_streaming_startup_violation_raises(self) -> None:
        result = make_qoe_result(startup_time_ms=10000)
        with pytest.raises(AssertionError, match="Startup"):
            _assert_slo(result, "streaming", max_startup_time_ms=5000)

    def test_streaming_rebuffer_violation_raises(self) -> None:
        result = make_qoe_result(startup_time_ms=1000, rebuffer_ratio=0.5)
        with pytest.raises(AssertionError, match="Rebuffer"):
            _assert_slo(
                result,
                "streaming",
                max_startup_time_ms=5000,
                max_rebuffer_ratio=0.0,
            )

    def test_conferencing_meets_slo(self) -> None:
        result = make_qoe_result(mos_score=4.2)
        _assert_slo(result, "conferencing", min_mos=3.5)

    def test_conferencing_mos_violation_raises(self) -> None:
        result = make_qoe_result(mos_score=2.0)
        with pytest.raises(AssertionError, match="MOS"):
            _assert_slo(result, "conferencing", min_mos=3.5)

    def test_unknown_app_type_raises(self) -> None:
        with pytest.raises(ValueError, match="Unknown app_type"):
            _assert_slo(make_qoe_result(), "gaming")


# ===========================================================================
# Background / preparation steps
# ===========================================================================


class TestSdwanApplianceOperational:
    """Tests for ``sdwan_appliance_operational``."""

    def test_dual_wan_populates_context(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sdwan: MagicMock,
        mock_tc1: MagicMock,
        mock_tc2: MagicMock,
        mock_qoe_client: MagicMock,
    ) -> None:
        device_manager.get_device_by_type.side_effect = [
            mock_sdwan,
            mock_qoe_client,
        ]
        device_manager.get_devices_by_type.return_value = {
            "wan1_tc": mock_tc1,
            "wan2_tc": mock_tc2,
        }

        sdwan_appliance_operational(vt_context, device_manager)

        assert vt_context.sdwan is mock_sdwan
        assert vt_context.wan1_tc is mock_tc1
        assert vt_context.wan2_tc is mock_tc2
        assert vt_context.lan_client is mock_qoe_client

    def test_single_wan_raises(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_sdwan: MagicMock,
        mock_tc1: MagicMock,
        mock_qoe_client: MagicMock,
    ) -> None:
        mock_sdwan.routing.get_wan_interface_status.return_value = {
            "wan1": SimpleNamespace(state="up"),
        }
        device_manager.get_device_by_type.side_effect = [
            mock_sdwan,
            mock_qoe_client,
        ]
        device_manager.get_devices_by_type.return_value = {"wan1_tc": mock_tc1}

        with pytest.raises(AssertionError, match="dual WAN"):
            sdwan_appliance_operational(vt_context, device_manager)


class TestNetworkConditionsSetToPreset:
    """Tests for ``network_conditions_set_to_preset`` (yielding)."""

    def test_pass_applies_to_both_wans(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        gen = _run_step(
            network_conditions_set_to_preset,
            context_with_devices,
            "pristine",
            vitro_config,
        )
        context_with_devices.wan1_tc.netem.set_impairment_profile.assert_called_once()
        context_with_devices.wan2_tc.netem.set_impairment_profile.assert_called_once()
        _drive_teardown(gen)

    def test_unknown_preset_raises_and_clears_partial(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        with pytest.raises(ValueError, match="Unknown preset"):
            _run_step(
                network_conditions_set_to_preset,
                context_with_devices,
                "bogus",
                vitro_config,
            )
        # Partial-rollback clears whatever was applied (nothing here, but still safe).
        context_with_devices.wan1_tc.netem.clear.assert_called()
        context_with_devices.wan2_tc.netem.clear.assert_called()

    def test_teardown_clears_both(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        gen = _run_step(
            network_conditions_set_to_preset,
            context_with_devices,
            "pristine",
            vitro_config,
        )
        _drive_teardown(gen)
        context_with_devices.wan1_tc.netem.clear.assert_called_once()
        context_with_devices.wan2_tc.netem.clear.assert_called_once()

    def test_teardown_swallows_errors(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        context_with_devices.wan1_tc.netem.clear.side_effect = RuntimeError(
            "device gone"
        )
        gen = _run_step(
            network_conditions_set_to_preset,
            context_with_devices,
            "pristine",
            vitro_config,
        )
        _drive_teardown(gen)  # must not raise
        context_with_devices.wan2_tc.netem.clear.assert_called_once()


class TestApplianceConfiguredSingleWan:
    """Tests for ``appliance_configured_single_wan`` (yielding)."""

    def test_pass_blocks_other_wan_and_pauses_sla(
        self,
        context_with_devices: SimpleNamespace,
    ) -> None:
        sdwan = context_with_devices.sdwan
        sdwan.is_sla_monitoring_active = True

        gen = _run_step(appliance_configured_single_wan, context_with_devices, "wan1")

        sdwan.stop_sla_monitoring.assert_called_once()
        sdwan.wan_admin.bring_wan_down.assert_called_once_with("wan2")
        assert context_with_devices.active_wan == "wan1"
        assert context_with_devices.blocked_wans == ["wan2"]

        _drive_teardown(gen)
        sdwan.wan_admin.bring_wan_up.assert_any_call("wan2")
        sdwan.start_sla_monitoring.assert_called_once()

    def test_unknown_active_wan_raises_no_mutation(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        sdwan = context_with_devices.sdwan
        with pytest.raises(ValueError, match="not found"):
            _run_step(
                appliance_configured_single_wan,
                context_with_devices,
                "wan99",
            )
        sdwan.stop_sla_monitoring.assert_not_called()
        sdwan.wan_admin.bring_wan_down.assert_not_called()

    def test_teardown_swallows_restore_errors(
        self,
        context_with_devices: SimpleNamespace,
    ) -> None:
        sdwan = context_with_devices.sdwan
        sdwan.wan_admin.bring_wan_up.side_effect = RuntimeError("can't restore")
        gen = _run_step(appliance_configured_single_wan, context_with_devices, "wan1")
        _drive_teardown(gen)  # must not raise

    def test_teardown_skips_sla_restart_if_was_inactive(
        self,
        context_with_devices: SimpleNamespace,
    ) -> None:
        sdwan = context_with_devices.sdwan
        sdwan.is_sla_monitoring_active = False
        gen = _run_step(appliance_configured_single_wan, context_with_devices, "wan1")
        _drive_teardown(gen)
        sdwan.start_sla_monitoring.assert_not_called()


class TestNetworkConditionsSetOnActiveWan:
    """Tests for ``network_conditions_set_on_active_wan`` (yielding)."""

    def test_pass_applies_to_active_wan(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        context_with_devices.active_wan = "wan1"
        gen = _run_step(
            network_conditions_set_on_active_wan,
            context_with_devices,
            "satellite",
            vitro_config,
        )
        context_with_devices.wan1_tc.netem.set_impairment_profile.assert_called_once()
        context_with_devices.wan2_tc.netem.set_impairment_profile.assert_not_called()
        _drive_teardown(gen)
        context_with_devices.wan1_tc.netem.clear.assert_called_once()

    def test_unknown_preset_raises_and_clears(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        context_with_devices.active_wan = "wan1"
        with pytest.raises(ValueError, match="Unknown preset"):
            _run_step(
                network_conditions_set_on_active_wan,
                context_with_devices,
                "bogus",
                vitro_config,
            )
        context_with_devices.wan1_tc.netem.clear.assert_called()

    def test_teardown_swallows_errors(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        context_with_devices.active_wan = "wan1"
        context_with_devices.wan1_tc.netem.clear.side_effect = RuntimeError("boom")
        gen = _run_step(
            network_conditions_set_on_active_wan,
            context_with_devices,
            "pristine",
            vitro_config,
        )
        _drive_teardown(gen)  # must not raise


# ===========================================================================
# Traffic generator steps
# ===========================================================================


class TestTrafficGeneratorsAvailable:
    """Tests for ``traffic_generators_available``."""

    def test_pass_both_present(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_lan_tg: MagicMock,
        mock_north_tg: MagicMock,
    ) -> None:
        device_manager.get_devices_by_type.return_value = {
            "lan_traffic_gen": mock_lan_tg,
            "north_traffic_gen": mock_north_tg,
        }
        traffic_generators_available(vt_context, device_manager)
        assert vt_context.lan_traffic_gen is mock_lan_tg
        assert vt_context.north_traffic_gen is mock_north_tg

    def test_missing_one_raises(
        self,
        vt_context: SimpleNamespace,
        device_manager: MagicMock,
        mock_lan_tg: MagicMock,
    ) -> None:
        device_manager.get_devices_by_type.return_value = {
            "lan_traffic_gen": mock_lan_tg,
        }
        with pytest.raises(AssertionError, match="north_traffic_gen"):
            traffic_generators_available(vt_context, device_manager)


class TestNetworkOpsStartsUpstreamTraffic:
    """Tests for ``network_ops_starts_upstream_traffic`` (yielding)."""

    def test_pass_starts_flow_and_records_state(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        lan_iperf = context_with_devices.lan_traffic_gen.iperf_generator
        lan_iperf.start_traffic.return_value = "flow-1"
        # ``active_flows`` queried at teardown — make membership check work.
        lan_iperf.active_flows = ["flow-1"]

        gen = _run_step(network_ops_starts_upstream_traffic, context_with_devices, 50)

        spec = lan_iperf.start_traffic.call_args.args[0]
        assert spec.destination == "172.16.0.20"
        assert spec.bandwidth_mbps == pytest.approx(50 / BE_OVERSHOOT_FACTOR)
        assert spec.protocol == "udp"
        assert context_with_devices.upstream_flow_id == "flow-1"
        assert context_with_devices.upstream_requested_mbps == 50

        _drive_teardown(gen)
        lan_iperf.stop_traffic.assert_called_once_with("flow-1")

    def test_teardown_skips_stop_when_flow_already_gone(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        lan_iperf = context_with_devices.lan_traffic_gen.iperf_generator
        lan_iperf.start_traffic.return_value = "flow-2"
        lan_iperf.active_flows = []  # already finished

        gen = _run_step(network_ops_starts_upstream_traffic, context_with_devices, 10)
        _drive_teardown(gen)
        lan_iperf.stop_traffic.assert_not_called()

    def test_teardown_swallows_stop_errors(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        lan_iperf = context_with_devices.lan_traffic_gen.iperf_generator
        lan_iperf.start_traffic.return_value = "flow-3"
        lan_iperf.active_flows = ["flow-3"]
        lan_iperf.stop_traffic.side_effect = RuntimeError("stuck flow")

        gen = _run_step(network_ops_starts_upstream_traffic, context_with_devices, 10)
        _drive_teardown(gen)  # must not raise


class TestNetworkOpsStopsUpstreamTraffic:
    """Tests for ``network_ops_stops_upstream_traffic``."""

    def test_pass_premise_met(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.upstream_flow_id = "flow-1"
        context_with_devices.upstream_requested_mbps = 50
        context_with_devices.lan_traffic_gen.iperf_generator.stop_traffic.return_value = make_traffic_result(
            sent_mbps=40, loss_percent=2.5
        )
        network_ops_stops_upstream_traffic(context_with_devices)
        assert context_with_devices.upstream_traffic_result.sent_mbps == 40

    def test_premise_not_met_raises(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        context_with_devices.upstream_flow_id = "flow-1"
        context_with_devices.upstream_requested_mbps = 100
        context_with_devices.lan_traffic_gen.iperf_generator.stop_traffic.return_value = make_traffic_result(
            sent_mbps=BE_PREMISE_FLOOR * 100 - 1, loss_percent=0.0
        )
        with pytest.raises(AssertionError, match="premise not met"):
            network_ops_stops_upstream_traffic(context_with_devices)


# ===========================================================================
# WAN status verification steps
# ===========================================================================


class TestNetworkOpsVerifiesWanLinksUp:
    """Tests for ``network_ops_verifies_wan_links_up``."""

    def test_pass_both_up(self, context_with_devices: SimpleNamespace) -> None:
        network_ops_verifies_wan_links_up(context_with_devices)

    def test_fail_one_down_raises(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.sdwan.routing.get_wan_interface_status.return_value = {
            "wan1": SimpleNamespace(state="up"),
            "wan2": SimpleNamespace(state="down"),
        }
        with pytest.raises(AssertionError, match="wan2.*'up'.*'down'"):
            network_ops_verifies_wan_links_up(context_with_devices)

    def test_fail_missing_wan_raises(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        context_with_devices.sdwan.routing.get_wan_interface_status.return_value = {
            "wan1": SimpleNamespace(state="up"),
        }
        with pytest.raises(AssertionError, match="wan2"):
            network_ops_verifies_wan_links_up(context_with_devices)


class TestNetworkOpsVerifiesActivePathGiven:
    """Tests for the Given variant (polling)."""

    def test_pass_active_matches(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan1"
        )
        network_ops_verifies_active_path_given(context_with_devices, "wan1")

    def test_fail_timeout_raises(
        self, context_with_devices: SimpleNamespace, fast_time: None
    ) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan2"
        )
        with pytest.raises(AssertionError, match="Path switch"):
            network_ops_verifies_active_path_given(context_with_devices, "wan1")


class TestNetworkOpsVerifiesActivePath:
    """Tests for the Then variant (instant assert)."""

    def test_pass_matches(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan1"
        )
        network_ops_verifies_active_path(context_with_devices, "wan1")

    def test_fail_mismatch_raises(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan2"
        )
        with pytest.raises(AssertionError, match="Expected.*wan1.*wan2"):
            network_ops_verifies_active_path(context_with_devices, "wan1")


# ===========================================================================
# Application session steps
# ===========================================================================


class TestRemoteWorkerStartsSession:
    """Tests for ``remote_worker_starts_session``."""

    @pytest.mark.parametrize(
        "app_type, method",
        [
            ("productivity", "measure_productivity"),
            ("streaming", "measure_streaming"),
            ("conferencing", "measure_conferencing"),
        ],
    )
    def test_pass_measures_and_records(
        self,
        context_with_devices: SimpleNamespace,
        app_type: str,
        method: str,
    ) -> None:
        result = make_qoe_result()
        getattr(
            context_with_devices.lan_client.qoe_browser, method
        ).return_value = result
        remote_worker_starts_session(context_with_devices, app_type)
        assert context_with_devices.app_session_baseline is result
        assert context_with_devices.app_type == app_type

    def test_unknown_app_type_raises(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        with pytest.raises(ValueError, match="Unknown application type"):
            remote_worker_starts_session(context_with_devices, "gaming")


class TestRemoteWorkerConfirmsResponsive:
    """Tests for ``remote_worker_confirms_responsive``."""

    def test_pass_meets_slo(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.app_session_baseline = make_qoe_result(
            ttfb_ms=100, load_time_ms=2000
        )
        remote_worker_confirms_responsive(context_with_devices, "productivity")

    def test_fail_violates_slo(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.app_session_baseline = make_qoe_result(
            ttfb_ms=99999, load_time_ms=99999
        )
        with pytest.raises(AssertionError):
            remote_worker_confirms_responsive(context_with_devices, "productivity")


class TestRemoteWorkerLoadsProductivityPage:
    """Tests for ``remote_worker_loads_productivity_page``."""

    def test_records_baseline(self, context_with_devices: SimpleNamespace) -> None:
        result = make_qoe_result(ttfb_ms=80, load_time_ms=1500, success=True)
        context_with_devices.lan_client.qoe_browser.measure_productivity.return_value = result
        remote_worker_loads_productivity_page(context_with_devices)
        context_with_devices.lan_client.qoe_browser.measure_productivity.assert_called_once()
        assert context_with_devices.app_session_baseline is result
        assert context_with_devices.app_type == "productivity"

    def test_propagates_browser_failure_object(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        # The step itself does not assert success — it only records. The SLO
        # check happens in the corresponding Then step.
        result = make_qoe_result(success=False, ttfb_ms=0, load_time_ms=0)
        context_with_devices.lan_client.qoe_browser.measure_productivity.return_value = result
        remote_worker_loads_productivity_page(context_with_devices)
        assert context_with_devices.app_session_baseline.success is False


class TestRemoteWorkerConfirmsProductivitySlo:
    """Tests for ``remote_worker_confirms_productivity_slo``."""

    def test_pass_within_slo(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.app_session_baseline = make_qoe_result(
            ttfb_ms=100, load_time_ms=2000, success=True
        )
        remote_worker_confirms_productivity_slo(context_with_devices, 200, 3000)

    def test_fail_ttfb_violation(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.app_session_baseline = make_qoe_result(
            ttfb_ms=999, load_time_ms=2000, success=True
        )
        with pytest.raises(AssertionError, match="TTFB"):
            remote_worker_confirms_productivity_slo(context_with_devices, 200, 3000)

    def test_fail_load_violation(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.app_session_baseline = make_qoe_result(
            ttfb_ms=100, load_time_ms=99999, success=True
        )
        with pytest.raises(AssertionError, match="Load time"):
            remote_worker_confirms_productivity_slo(context_with_devices, 200, 3000)

    def test_fail_browser_failure(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.app_session_baseline = make_qoe_result(success=False)
        with pytest.raises(AssertionError, match="Productivity measurement failed"):
            remote_worker_confirms_productivity_slo(context_with_devices, 200, 3000)


class TestRemoteWorkerStartsSessionOverScheme:
    """Tests for ``remote_worker_starts_session_over_scheme``."""

    @pytest.mark.parametrize("scheme", list(PRODUCTIVITY_URLS))
    def test_pass_known_scheme(
        self, context_with_devices: SimpleNamespace, scheme: str
    ) -> None:
        result = make_qoe_result()
        context_with_devices.lan_client.qoe_browser.measure_productivity.return_value = result
        remote_worker_starts_session_over_scheme(
            context_with_devices, "productivity", scheme
        )
        called_url = context_with_devices.lan_client.qoe_browser.measure_productivity.call_args.args[
            0
        ]
        assert called_url == PRODUCTIVITY_URLS[scheme]
        assert context_with_devices.app_session_baseline is result

    def test_unknown_scheme_raises(self, context_with_devices: SimpleNamespace) -> None:
        with pytest.raises(ValueError, match="Unknown scheme"):
            remote_worker_starts_session_over_scheme(
                context_with_devices, "productivity", "ftp"
            )


class TestRemoteWorkerConfirmsProtocol:
    """Tests for ``remote_worker_confirms_protocol``."""

    def test_pass_matches(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.app_session_baseline = make_qoe_result(protocol="h3")
        remote_worker_confirms_protocol(context_with_devices, "h3")

    def test_fail_mismatch(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.app_session_baseline = make_qoe_result(protocol="http/1.1")
        with pytest.raises(AssertionError, match="Protocol mismatch"):
            remote_worker_confirms_protocol(context_with_devices, "h3")

    def test_fail_protocol_missing(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.app_session_baseline = make_qoe_result(protocol=None)
        with pytest.raises(AssertionError, match="Protocol not reported"):
            remote_worker_confirms_protocol(context_with_devices, "h3")


class TestRemoteWorkerConfirmsSessionFunctional:
    """Tests for ``remote_worker_confirms_session_functional``."""

    def test_pass_meets_slo(self, context_with_devices: SimpleNamespace) -> None:
        result = make_qoe_result(ttfb_ms=100, load_time_ms=2000)
        context_with_devices.lan_client.qoe_browser.measure_productivity.return_value = result
        remote_worker_confirms_session_functional(context_with_devices, "productivity")
        assert context_with_devices.last_qoe_result is result

    def test_fail_violates_slo(self, context_with_devices: SimpleNamespace) -> None:
        result = make_qoe_result(ttfb_ms=99999, load_time_ms=99999)
        context_with_devices.lan_client.qoe_browser.measure_productivity.return_value = result
        with pytest.raises(AssertionError):
            remote_worker_confirms_session_functional(
                context_with_devices, "productivity"
            )


# ===========================================================================
# Unreachable URL steps
# ===========================================================================


class TestRemoteWorkerNavigatesUnreachable:
    """Tests for ``remote_worker_navigates_unreachable``."""

    def test_records_result(self, context_with_devices: SimpleNamespace) -> None:
        result = make_qoe_result(success=False)
        context_with_devices.lan_client.qoe_browser.measure_productivity.return_value = result
        remote_worker_navigates_unreachable(context_with_devices)
        assert context_with_devices.last_qoe_result is result


class TestRemoteWorkerBrowserReportsFailure:
    """Tests for ``remote_worker_browser_reports_failure``."""

    def test_pass_browser_failed(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.last_qoe_result = make_qoe_result(success=False)
        remote_worker_browser_reports_failure(context_with_devices)

    def test_fail_browser_succeeded(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        context_with_devices.last_qoe_result = make_qoe_result(success=True)
        with pytest.raises(AssertionError, match="Expected request to fail"):
            remote_worker_browser_reports_failure(context_with_devices)


# ===========================================================================
# WAN impairment steps
# ===========================================================================


class TestWanLinkCompleteFailure:
    """Tests for ``wan_link_complete_failure`` (yielding)."""

    def test_pass_applies_full_loss_and_clears_on_teardown(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        gen = _run_step(wan_link_complete_failure, context_with_devices, "wan1")
        profile = (
            context_with_devices.wan1_tc.netem.set_impairment_profile.call_args.args[0]
        )
        assert profile.loss_percent == 100.0
        assert profile.bandwidth_limit_mbps is None
        assert context_with_devices.impaired_wan == "wan1"

        _drive_teardown(gen)
        context_with_devices.wan1_tc.netem.clear.assert_called_once()

    def test_unknown_wan_raises(self, context_with_devices: SimpleNamespace) -> None:
        with pytest.raises(ValueError, match="No TrafficController"):
            _run_step(wan_link_complete_failure, context_with_devices, "wan99")

    def test_teardown_swallows_clear_errors(
        self, context_with_devices: SimpleNamespace
    ) -> None:
        context_with_devices.wan1_tc.netem.clear.side_effect = RuntimeError("boom")
        gen = _run_step(wan_link_complete_failure, context_with_devices, "wan1")
        _drive_teardown(gen)


class TestWanLinkDegraded:
    """Tests for ``wan_link_degraded`` (yielding)."""

    def test_pass_applies_preset_and_clears(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        gen = _run_step(
            wan_link_degraded,
            context_with_devices,
            "wan2",
            "satellite",
            vitro_config,
        )
        context_with_devices.wan2_tc.netem.set_impairment_profile.assert_called_once()
        assert context_with_devices.impaired_wan == "wan2"
        _drive_teardown(gen)
        context_with_devices.wan2_tc.netem.clear.assert_called_once()

    def test_unknown_wan_raises(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        with pytest.raises(ValueError, match="No TrafficController"):
            _run_step(
                wan_link_degraded,
                context_with_devices,
                "wan99",
                "satellite",
                vitro_config,
            )

    def test_unknown_preset_raises(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        with pytest.raises(ValueError, match="Unknown preset"):
            _run_step(
                wan_link_degraded,
                context_with_devices,
                "wan1",
                "bogus",
                vitro_config,
            )

    def test_teardown_swallows_errors(
        self,
        context_with_devices: SimpleNamespace,
        vitro_config: SimpleNamespace,
    ) -> None:
        context_with_devices.wan1_tc.netem.clear.side_effect = RuntimeError("boom")
        gen = _run_step(
            wan_link_degraded,
            context_with_devices,
            "wan1",
            "pristine",
            vitro_config,
        )
        _drive_teardown(gen)


class TestWanLinkRecovers:
    """Tests for ``wan_link_recovers``."""

    def test_pass_clears(self, context_with_devices: SimpleNamespace) -> None:
        wan_link_recovers(context_with_devices, "wan1")
        context_with_devices.wan1_tc.netem.clear.assert_called_once()

    def test_unknown_wan_raises(self, context_with_devices: SimpleNamespace) -> None:
        with pytest.raises(ValueError, match="No TrafficController"):
            wan_link_recovers(context_with_devices, "wan99")


# ===========================================================================
# Failover convergence steps
# ===========================================================================


class TestApplianceConvergesWithinSlo:
    """Tests for ``appliance_converges_within_slo``."""

    def test_pass_converges(
        self,
        context_with_devices: SimpleNamespace,
    ) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan2"
        )
        appliance_converges_within_slo(context_with_devices, "wan2", 1000)
        assert context_with_devices.convergence_ms is not None

    def test_fail_timeout(
        self, context_with_devices: SimpleNamespace, fast_time: None
    ) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan1"
        )
        with pytest.raises(AssertionError, match="Path switch"):
            appliance_converges_within_slo(context_with_devices, "wan2", 500)


class TestApplianceSteersTraffic:
    """Tests for ``appliance_steers_traffic``."""

    def test_pass(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan1"
        )
        appliance_steers_traffic(context_with_devices, "wan1")
        assert context_with_devices.steer_ms is not None

    def test_fail_timeout(
        self, context_with_devices: SimpleNamespace, fast_time: None
    ) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan1"
        )
        with pytest.raises(AssertionError, match="Path switch"):
            appliance_steers_traffic(context_with_devices, "wan2")


class TestApplianceFailsBack:
    """Tests for ``appliance_fails_back``."""

    def test_pass(self, context_with_devices: SimpleNamespace) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan1"
        )
        appliance_fails_back(context_with_devices, "wan1")
        assert context_with_devices.failback_ms is not None

    def test_fail_timeout(
        self, context_with_devices: SimpleNamespace, fast_time: None
    ) -> None:
        context_with_devices.sdwan.routing.get_active_wan_interface.return_value = (
            "wan2"
        )
        with pytest.raises(AssertionError, match="Path switch"):
            appliance_fails_back(context_with_devices, "wan1")
