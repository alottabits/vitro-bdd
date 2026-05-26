"""Robot Framework keyword library for UC-CPE-FW-01..05 (cpe-gateway example).

Mirror of ``test_suites/pytest_fw/step_defs/firewall_steps.py``: same
testprotocols-typed device access, same testoperations imports, same
behaviour. The only structural difference is **teardown**: pytest-bdd
uses ``yield`` mid-function, Robot uses listener-based LIFO
registration via ``robotframework_vitro.listener.get_listener()
.register_teardown(...)``. State-creating keywords register a static
cleanup function immediately after the mutation; the VitroListener
drains the stack at test end (idempotent via existence-check, real
infrastructure errors propagate).

Vendor-specific concerns (UCI zone naming, prplOS console quirks) live
inside the driver impls in ``vitro_plugins/cpe/cpe_plugin/devices/impls/``;
keywords stay protocol-typed.
"""

from __future__ import annotations

import datetime
from typing import Any, cast

from robot.api.deco import keyword
from robotframework_vitro import get_device_manager
from testoperations.firewall import reset_to_factory_default
from testoperations.network_endpoint import wait_for_endpoint_ready
from testprotocols.devices.client import LanClientDevice
from testprotocols.devices.cpe import CpeDevice
from testprotocols.devices.wan import WanServerDevice
from testprotocols.models.firewall import FirewallRule, PortMapping

# Same role-table mapping as the pytest-bdd suite: semantic labels →
# device-shape protocol. Keeps the Robot test layer vendor-agnostic.
_LOCATION_TO_PROTOCOL: dict[str, type] = {
    "WAN": WanServerDevice,
    "LAN": LanClientDevice,
}

ScenarioEndpoint = WanServerDevice | LanClientDevice


def _get_listener():
    """Lazy import for ``get_listener`` per the robotframework-vitro README.

    Robot's library loader can pull this module before the listener's
    own module is fully initialised — resolving ``get_listener`` at
    call time instead of import time keeps that path safe.
    """
    from robotframework_vitro import get_listener

    return get_listener()


class FirewallKeywords:
    """All UC-CPE-FW-* keywords. Single library class so VitroListener
    can resolve every keyword via one Robot ``Library`` import."""

    # ROBOT_LIBRARY_SCOPE drives instantiation cadence; per-suite gives a
    # fresh ``self._context`` for each .robot file's test run.
    ROBOT_LIBRARY_SCOPE = "SUITE"

    def __init__(self) -> None:
        # Robot has no ``vt_context`` fixture; we keep the same shape on
        # ``self._context`` so keyword logic stays parallel to step defs.
        self._context: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _ctx(self) -> dict[str, Any]:
        return self._context

    def _require_role(self, role: str) -> Any:
        ctx = self._ctx()
        if role not in ctx:
            raise AssertionError(
                f"Role {role!r} not bound to a device. Available roles: "
                f"{sorted(k for k in ctx if not k.startswith('_'))}."
            )
        return ctx[role]

    def _cpe(self) -> CpeDevice:
        return cast(CpeDevice, self._require_role("cpe"))

    def _endpoint(self, role: str) -> ScenarioEndpoint:
        return cast(ScenarioEndpoint, self._require_role(role))

    # ------------------------------------------------------------------
    # Background / setup keywords
    # ------------------------------------------------------------------

    @keyword("CPE Is In Its Factory-Default Firewall State")
    def cpe_factory_default_state(self) -> None:
        """Discover the CPE and reset its firewall to factory-default state.

        Mirrors ``cpe_factory_default_state`` from the pytest-bdd suite.
        Uses the module-level ``get_device_manager`` accessor exported
        by ``robotframework_vitro`` so the keyword body stays a plain
        Python call — no need to instantiate ``VitroLibrary`` just to
        reach the DeviceManager.
        """
        dm = get_device_manager()
        cpe = dm.get_device_by_type(CpeDevice)
        self._ctx()["cpe"] = cpe
        reset_to_factory_default(cpe.firewall)

    @keyword("Discover Devices For Use Case")
    def discover_devices_for_use_case(self, **role_to_location: str) -> None:
        """Bind each ``role=LOCATION`` kwarg to a distinct typed device.

        Robot equivalent of the pytest-bdd datatable Background step.
        Devices are looked up by protocol type (WanServerDevice /
        LanClientDevice), sorted by ``device_name`` for determinism,
        and assigned in iteration order so a second role at the same
        location gets the next inventory device.

        Usage in a .robot test::

            Discover Devices For Use Case    wan_server=WAN  wan_client=WAN  lan_server=LAN
        """
        dm = get_device_manager()
        ctx = self._ctx()
        pools: dict[str, dict[str, Any]] = {}
        assigned_names: set[str] = set()

        for role, location in role_to_location.items():
            protocol = _LOCATION_TO_PROTOCOL.get(location)
            if protocol is None:
                raise AssertionError(
                    f"network_location={location!r} on role={role!r} is "
                    f"not mapped to a device-shape protocol. Known: "
                    f"{sorted(_LOCATION_TO_PROTOCOL)}."
                )
            if location not in pools:
                pools[location] = dm.get_devices_by_type(protocol)

            candidates = sorted(
                (
                    d
                    for name, d in pools[location].items()
                    if name not in assigned_names
                ),
                key=lambda d: d.device_name,
            )
            if not candidates:
                raise AssertionError(
                    f"No {protocol.__name__} device available for "
                    f"role={role!r} at network_location={location!r}. "
                    f"Already assigned: {sorted(assigned_names)}."
                )
            chosen = candidates[0]
            ctx[role] = chosen
            assigned_names.add(chosen.device_name)

        ctx["scenario_start_time"] = datetime.datetime.now()

    # ------------------------------------------------------------------
    # Probe / reachability keywords
    # ------------------------------------------------------------------

    def _probe_cpe_wan(self, role: str, port: int, timeout: int | None) -> None:
        actor = self._endpoint(role)
        wan_ip = self._cpe().wan_endpoint.get_ipv4_addr()
        kwargs: dict[str, int] = {"timeout": timeout} if timeout is not None else {}
        reachable = actor.network_probe.tcp_can_connect(wan_ip, port, **kwargs)
        ctx = self._ctx()
        ctx["last_probe_reachable"] = reachable
        ctx["last_probe_target"] = ("cpe_wan", wan_ip, port)

    @keyword("Probes The CPE's WAN IP On Port")
    def probes_cpe_wan_port(self, role: str, port: int) -> None:
        """Default-timeout TCP probe from *role* against the CPE's WAN IP:port.

        ``port`` arrives as an ``int`` — Robot 3.1+ type-converts
        arguments from the Python type hint before the keyword runs,
        so no explicit cast is needed inside the body. Same applies to
        every other ``int``-typed argument in this library.
        """
        self._probe_cpe_wan(role, port, timeout=None)

    @keyword("Probes The CPE's WAN IP On Port Within Seconds")
    def probes_cpe_wan_port_within_seconds(
        self, role: str, port: int, timeout: int
    ) -> None:
        """Explicit-timeout TCP probe variant for impaired-path scenarios."""
        self._probe_cpe_wan(role, port, timeout=timeout)

    @keyword("CPE Denies The Connection")
    def cpe_denies_connection(self) -> None:
        """Assert the most recent probe did NOT establish a connection."""
        ctx = self._ctx()
        reachable = ctx.get("last_probe_reachable")
        if reachable is None:
            raise AssertionError("No prior probe recorded; cannot assess denial.")
        if reachable is not False:
            raise AssertionError(
                f"Expected CPE to deny the probe, got reachable=True for target "
                f"{ctx.get('last_probe_target')!r}."
            )

    # ------------------------------------------------------------------
    # HTTP-GET / reachability keywords
    # ------------------------------------------------------------------

    @keyword("Issues An HTTP GET To")
    def issues_http_get_to(self, role: str, target_role: str) -> None:
        """*role* curls ``http://<target_role's data-plane IP>/`` and records reachability."""
        actor = self._endpoint(role)
        target = self._endpoint(target_role)
        target_ip = target.data_plane_endpoint.get_ipv4_addr()
        reachable = actor.http_client.curl(target_ip, protocol="http")
        ctx = self._ctx()
        ctx["last_http_target"] = target_role
        ctx["last_http_reachable"] = reachable

    @keyword("Issues An HTTP GET Via CPE WAN IP On Port")
    def issues_http_get_via_cpe_wan(
        self, role: str, target_role: str, port: int
    ) -> None:
        """*role* curls ``http://<cpe_wan_ip>:<port>/`` and records reachability.

        Semantic target is ``target_role`` (the LAN-side service the CPE
        forwards to) even though the URL uses the CPE's WAN IP.
        """
        actor = self._endpoint(role)
        wan_ip = self._cpe().wan_endpoint.get_ipv4_addr()
        # Verify the target role is bound so the Then assertion is meaningful.
        self._require_role(target_role)
        reachable = actor.http_client.curl(wan_ip, protocol="http", port=port)
        ctx = self._ctx()
        ctx["last_http_target"] = target_role
        ctx["last_http_reachable"] = reachable

    @keyword("Is Reachable")
    def is_reachable(self, target_role: str) -> None:
        """Assert the last HTTP GET hit *target_role* and got any HTTP response."""
        ctx = self._ctx()
        last_target = ctx.get("last_http_target")
        last_reachable = ctx.get("last_http_reachable")
        if last_target is None or last_reachable is None:
            raise AssertionError(
                "No prior HTTP GET recorded; cannot assess reachability."
            )
        if last_target != target_role:
            raise AssertionError(
                f"Last HTTP GET was to {last_target!r}, not {target_role!r}."
            )
        if last_reachable is not True:
            raise AssertionError(
                f"Expected {target_role!r} to be reachable (any HTTP response), "
                f"got reachable=False (no TCP+HTTP round-trip)."
            )

    @keyword("Is Not Reachable")
    def is_not_reachable(self, target_role: str) -> None:
        """Counterpart of ``Is Reachable``: assert the last GET got no response."""
        ctx = self._ctx()
        last_target = ctx.get("last_http_target")
        last_reachable = ctx.get("last_http_reachable")
        if last_target is None or last_reachable is None:
            raise AssertionError(
                "No prior HTTP GET recorded; cannot assess reachability."
            )
        if last_target != target_role:
            raise AssertionError(
                f"Last HTTP GET was to {last_target!r}, not {target_role!r}."
            )
        if last_reachable is not False:
            raise AssertionError(
                f"Expected {target_role!r} to be unreachable (no HTTP response), "
                f"got reachable=True (round-trip succeeded)."
            )

    # ------------------------------------------------------------------
    # Port-forward keywords (UC-CPE-FW-02 / UC-CPE-FW-05)
    # ------------------------------------------------------------------

    @keyword("Operator Adds Port Forward")
    def operator_adds_port_forward(
        self,
        name: str,
        ext_port: int,
        target_role: str,
        int_port: int,
    ) -> None:
        """Add a TCP port forward via the Firewall capability; register teardown.

        Cleanup is registered via ``VitroListener.register_teardown`` so
        the LIFO stack drains it at test end. Idempotent via existence
        check; real infrastructure failures (UCI commit, SSH loss) at
        teardown time propagate instead of being swallowed.
        """
        cpe = self._cpe()
        target = self._endpoint(target_role)

        mapping = PortMapping(
            name=name,
            external_port=ext_port,
            protocol="tcp",
            internal_host=target.data_plane_endpoint.get_ipv4_addr(),
            internal_port=int_port,
        )
        cpe.firewall.add_port_mapping(mapping)

        _get_listener().register_teardown(
            f"Remove port forward {name!r} (if still present)",
            FirewallKeywords._cleanup_port_forward,
            cpe,
            name,
        )

    @staticmethod
    def _cleanup_port_forward(cpe: Any, name: str) -> None:
        """Static teardown helper: remove the port mapping iff it's still present.

        Re-running this is safe — the explicit ``Operator Removes Port
        Forward`` step may have already removed the mapping during the
        scenario. ``list_port_mappings`` failures propagate (e.g. SSH
        loss), they're not infrastructure-OK.
        """
        still_present = any(m.name == name for m in cpe.firewall.list_port_mappings())
        if still_present:
            cpe.firewall.remove_port_mapping(name)

    @keyword("Operator Removes Port Forward")
    def operator_removes_port_forward(self, name: str) -> None:
        """Explicit port-mapping removal via the Firewall capability."""
        self._cpe().firewall.remove_port_mapping(name)

    # ------------------------------------------------------------------
    # Egress-deny rule keywords (UC-CPE-FW-03)
    # ------------------------------------------------------------------

    @staticmethod
    def _egress_deny_rule_name(role: str, target_role: str) -> str:
        return f"deny_{role}_to_{target_role}"

    @keyword("Admin Adds Egress Deny Rule For To")
    def admin_adds_egress_deny_rule(self, role: str, target_role: str) -> None:
        """Add a LAN→WAN drop rule on the CPE's FORWARD chain; register teardown.

        Uses the protocol-standard ``FORWARD`` chain (per
        ``testprotocols.packet_filter`` contract); the driver translates
        to UCI wildcard zones. ``src_cidr``/``dst_cidr`` resolve from
        each role's ``data_plane_endpoint`` so the rule matches the
        actual flow.
        """
        cpe = self._cpe()
        actor = self._endpoint(role)
        target = self._endpoint(target_role)

        src_ip = actor.data_plane_endpoint.get_ipv4_addr()
        dst_ip = target.data_plane_endpoint.get_ipv4_addr()
        rule_name = self._egress_deny_rule_name(role, target_role)

        rule = FirewallRule(
            name=rule_name,
            action="deny",
            protocol="any",
            src_cidr=f"{src_ip}/32",
            dst_cidr=f"{dst_ip}/32",
            dst_port="any",
        )
        cpe.firewall.add_rule("FORWARD", rule)

        _get_listener().register_teardown(
            f"Remove egress deny rule {rule_name!r} (if still present)",
            FirewallKeywords._cleanup_egress_deny_rule,
            cpe,
            rule_name,
        )

    @staticmethod
    def _cleanup_egress_deny_rule(cpe: Any, rule_name: str) -> None:
        """Static teardown helper for egress-deny rules. See port-forward variant."""
        still_present = any(
            r.name == rule_name for r in cpe.firewall.list_rules("FORWARD")
        )
        if still_present:
            cpe.firewall.remove_rule("FORWARD", rule_name)

    @keyword("Admin Removes Egress Deny Rule For To")
    def admin_removes_egress_deny_rule(self, role: str, target_role: str) -> None:
        """Explicit removal of the deterministically-named egress-deny rule."""
        self._cpe().firewall.remove_rule(
            "FORWARD", self._egress_deny_rule_name(role, target_role)
        )

    # ------------------------------------------------------------------
    # Reboot lifecycle keywords (UC-CPE-FW-05)
    # ------------------------------------------------------------------

    @keyword("Operator Reboots The CPE")
    def operator_reboots_the_cpe(self) -> None:
        """Issue a reboot via the DeviceLifecycle capability.

        The impl captures a wall-clock baseline before the reboot
        command so the matching ``CPE Returns To Service Within ...``
        keyword can verify a Boot Inform that postdates the reboot
        we issued.
        """
        self._cpe().device_lifecycle.reset()

    @keyword("CPE Returns To Service Within Seconds")
    def cpe_returns_to_service_within_seconds(self, timeout: int) -> None:
        """Block until the driver verifies the CPE has returned to service.

        Stays agnostic about how the driver verifies — the cpe-gateway
        impl polls the ACS for a post-reboot Boot Inform. Raises
        ``TimeoutError`` if recovery is not confirmed within *timeout*
        seconds.
        """
        self._cpe().device_lifecycle.wait_for_boot(timeout_s=timeout)

    @keyword("Recovers Its LAN Network Connectivity Within Seconds")
    def recovers_lan_connectivity_within_seconds(self, role: str, timeout: int) -> None:
        """Poll *role*'s data-plane endpoint until non-empty IPv4 (DHCP recovery)."""
        actor = self._endpoint(role)
        wait_for_endpoint_ready(actor.data_plane_endpoint, timeout_s=timeout)
