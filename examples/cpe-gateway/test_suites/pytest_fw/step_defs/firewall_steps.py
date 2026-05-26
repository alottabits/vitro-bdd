"""Firewall step definitions for UC-CPE-FW-01..05 (cpe-gateway example).

All test↔device interaction routes through the typed capability
contracts in ``testprotocols`` — drivers expose protocol-shaped surfaces
(``HttpClient``, ``NetworkProbe``, ``CpeDevice.get_wan_ipv4_addr`` etc.)
and the steps never reach into ``device.config`` or ``execute_command``.

Role discovery is protocol-typed: WAN-side roles resolve from
``WanServerDevice`` devices in the inventory, LAN-side roles from
``LanClientDevice`` devices. Devices are sorted by name and assigned to
roles in row order — deterministic when multiple devices satisfy the
same protocol.

Coordination operations (e.g. clearing operator-added port mappings)
live in ``testoperations.firewall``.
"""

from __future__ import annotations

import datetime
from typing import Any, cast

from pytest_bdd import given, parsers, then, when
from testoperations.firewall import reset_to_factory_default
from testoperations.network_endpoint import wait_for_endpoint_ready
from testprotocols.devices.client import LanClientDevice
from testprotocols.devices.cpe import CpeDevice
from testprotocols.devices.wan import WanServerDevice
from testprotocols.models.firewall import FirewallRule, PortMapping

# Map the role-table ``network_location`` label onto the device-shape
# protocol that drivers in that segment satisfy. Keeps the Gherkin
# vocabulary semantic ("WAN" / "LAN") while resolution stays typed.
_LOCATION_TO_PROTOCOL: dict[str, type] = {
    "WAN": WanServerDevice,
    "LAN": LanClientDevice,
}

# Both WAN and LAN devices can act as scenario actors / targets. The
# union narrows mypy access to the subset both archetypes share
# (``network_probe``, ``http_client``, ``data_plane_endpoint``, etc.)
# — exactly what step defs actually use.
ScenarioEndpoint = WanServerDevice | LanClientDevice


# ============================================================================
# Helpers
# ============================================================================


def _require_role(vt_context: Any, role: str) -> Any:
    if not hasattr(vt_context, role):
        raise ValueError(
            f"Role {role!r} not bound to a device. "
            f"Available roles on vt_context: "
            f"{[a for a in dir(vt_context) if not a.startswith('_')]}"
        )
    return getattr(vt_context, role)


def get_cpe(vt_context: Any) -> CpeDevice:
    """Return the CPE bound to vt_context, typed as ``CpeDevice``.

    The cast is what gives step defs real mypy coverage for
    ``cpe.wan_endpoint.get_ipv4_addr()`` / ``cpe.firewall.add_port_mapping(...)``
    style calls. Trusts that the factory-default Background step bound a
    ``CpeDevice``-satisfying driver here.
    """
    return cast(CpeDevice, _require_role(vt_context, "cpe"))


def get_endpoint_by_role(vt_context: Any, role: str) -> ScenarioEndpoint:
    """Return the WAN- or LAN-side device bound to *role*, typed.

    Returns ``WanServerDevice | LanClientDevice`` so mypy can verify the
    capability calls step defs make through the handle (``network_probe``,
    ``http_client``, ``data_plane_endpoint``, etc. — all present on both
    archetypes). The cast trusts the role-table discovery step bound the
    right protocol type for the given role.
    """
    return cast(ScenarioEndpoint, _require_role(vt_context, role))


# Back-compat alias used by some unit tests / external code; new step
# defs should call ``get_endpoint_by_role`` (typed) or ``get_cpe``.
def get_device_by_role(vt_context: Any, role: str) -> Any:
    """Untyped lookup retained for back-compat. Prefer the typed variants."""
    return _require_role(vt_context, role)


# ============================================================================
# Background / Setup
# ============================================================================


@given("the CPE is in its factory-default firewall state")
def cpe_factory_default_state(device_manager: Any, vt_context: Any) -> None:
    """Discover the CPE (typed) and reset its firewall to factory-default state."""
    cpe = device_manager.get_device_by_type(CpeDevice)
    vt_context.cpe = cpe
    reset_to_factory_default(cpe.firewall)


@given("the following devices are required for this use case:")
def discover_devices_by_location(
    device_manager: Any,
    vt_context: Any,
    datatable: list[list[str]],
) -> None:
    """Bind each (role, network_location) row to a distinct typed device on vt_context.

    Devices are looked up by **protocol type** — WAN locations resolve from
    ``WanServerDevice``, LAN from ``LanClientDevice``. Matching devices are
    sorted by ``device_name`` and assigned in row order, so a second role
    at the same location deterministically gets the next inventory device.

    Also records ``vt_context.scenario_start_time`` for any later
    log-window queries.
    """
    pools: dict[str, dict[str, Any]] = {}
    assigned_names: set[str] = set()

    for row in datatable[1:]:  # skip header row
        role, location = row[0], row[1]
        protocol = _LOCATION_TO_PROTOCOL.get(location)
        if protocol is None:
            raise AssertionError(
                f"network_location={location!r} on role={role!r} is not mapped "
                f"to a device-shape protocol. Known: {sorted(_LOCATION_TO_PROTOCOL)}."
            )
        if location not in pools:
            pools[location] = device_manager.get_devices_by_type(protocol)

        candidates = sorted(
            (d for name, d in pools[location].items() if name not in assigned_names),
            key=lambda d: d.device_name,
        )
        if not candidates:
            raise AssertionError(
                f"No {protocol.__name__} device available for role={role!r} at "
                f"network_location={location!r}. Already assigned: "
                f"{sorted(assigned_names)}."
            )
        chosen = candidates[0]
        setattr(vt_context, role, chosen)
        assigned_names.add(chosen.device_name)

    vt_context.scenario_start_time = datetime.datetime.now()


# ============================================================================
# When / Then steps
# ============================================================================
#
# HTTP probes target the **built-in lighttpd** that ships with the
# test-components/wan and test-components/lan images on :80. The
# scenario asserts reachability, not a specific status code — a 403
# (lighttpd default with no index) still proves the LAN→CPE→WAN path is
# functional, which is the egress-unaffected guarantee the UC cares
# about.


def _probe_cpe_wan(role: str, port: int, vt_context: Any, timeout: int | None) -> None:
    """Common probe routine for the timeout-default and timeout-explicit variants."""
    actor = get_endpoint_by_role(vt_context, role)
    wan_ip = get_cpe(vt_context).wan_endpoint.get_ipv4_addr()
    kwargs: dict[str, int] = {"timeout": timeout} if timeout is not None else {}
    reachable = actor.network_probe.tcp_can_connect(wan_ip, port, **kwargs)
    vt_context.last_probe_reachable = reachable
    vt_context.last_probe_target = ("cpe_wan", wan_ip, port)


@when(parsers.parse("the {role} probes the CPE's WAN IP on port {port:d}"))
def role_probes_cpe_wan_port(role: str, port: int, vt_context: Any) -> None:
    """*role* runs a TCP connect probe against the CPE's WAN IP:port.

    Uses the ``NetworkProbe`` capability's default timeout. Stores
    ``vt_context.last_probe_reachable`` (bool) for the Then step.
    """
    _probe_cpe_wan(role, port, vt_context, timeout=None)


@when(
    parsers.parse(
        "the {role} probes the CPE's WAN IP on port {port:d} within {timeout:d} seconds"
    )
)
def role_probes_cpe_wan_port_within(
    role: str, port: int, timeout: int, vt_context: Any
) -> None:
    """*role* runs a TCP connect probe with an explicit timeout.

    Required when the WAN path is intentionally impaired (e.g. via
    ``NetemController``) or when a UC asserts a recovery SLO.
    """
    _probe_cpe_wan(role, port, vt_context, timeout=timeout)


@then("the CPE denies the connection")
def cpe_denies_connection(vt_context: Any) -> None:
    """Assert the most recent probe did NOT establish a connection."""
    reachable = getattr(vt_context, "last_probe_reachable", None)
    if reachable is None:
        raise AssertionError("No prior probe recorded; cannot assess denial.")
    assert reachable is False, (
        f"Expected CPE to deny the probe, got reachable=True for target "
        f"{vt_context.last_probe_target!r}."
    )


@when(parsers.parse("the {role} issues an HTTP GET to the {target_role}"))
def role_http_gets_target(role: str, target_role: str, vt_context: Any) -> None:
    """*role* curls the target's data-plane URL and records reachability.

    Uses ``HttpClient.curl`` which returns ``True`` iff the request
    produced any HTTP response (TCP+HTTP round-trip completed). The
    target's IP comes from the typed
    ``get_data_plane_ipv4_addr()`` device method.
    """
    actor = get_endpoint_by_role(vt_context, role)
    target = get_endpoint_by_role(vt_context, target_role)
    target_ip = target.data_plane_endpoint.get_ipv4_addr()
    reachable = actor.http_client.curl(target_ip, protocol="http")
    vt_context.last_http_target = target_role
    vt_context.last_http_reachable = reachable


@then(parsers.parse("the {target_role} is reachable"))
def target_is_reachable(target_role: str, vt_context: Any) -> None:
    """Assert the last HTTP GET hit *target_role* and got any HTTP response.

    Reachability means the TCP+HTTP round-trip completed end-to-end (any
    status code), proving the egress path through the CPE is functional.
    """
    last_target = getattr(vt_context, "last_http_target", None)
    last_reachable = getattr(vt_context, "last_http_reachable", None)
    if last_target is None or last_reachable is None:
        raise AssertionError("No prior HTTP GET recorded; cannot assess reachability.")
    assert last_target == target_role, (
        f"Last HTTP GET was to {last_target!r}, not {target_role!r}."
    )
    assert last_reachable is True, (
        f"Expected {target_role!r} to be reachable (any HTTP response), "
        f"got reachable=False (no TCP+HTTP round-trip)."
    )


@then(parsers.parse("the {target_role} is not reachable"))
def target_is_not_reachable(target_role: str, vt_context: Any) -> None:
    """Counterpart of ``target_is_reachable``: assert the last GET got no response.

    A reachable=False outcome means curl could not complete the TCP+HTTP
    round-trip — the path through the CPE is closed at the firewall.
    """
    last_target = getattr(vt_context, "last_http_target", None)
    last_reachable = getattr(vt_context, "last_http_reachable", None)
    if last_target is None or last_reachable is None:
        raise AssertionError("No prior HTTP GET recorded; cannot assess reachability.")
    assert last_target == target_role, (
        f"Last HTTP GET was to {last_target!r}, not {target_role!r}."
    )
    assert last_reachable is False, (
        f"Expected {target_role!r} to be unreachable (no HTTP response), "
        f"got reachable=True (round-trip succeeded)."
    )


# ============================================================================
# Port-forward steps (UC-CPE-FW-02 / UC-CPE-FW-05)
# ============================================================================


@when(
    parsers.parse(
        'the operator adds a port forward "{name}" from WAN port {ext_port:d} '
        "to the {target_role} on port {int_port:d}"
    )
)
def operator_adds_port_forward(
    name: str,
    ext_port: int,
    target_role: str,
    int_port: int,
    vt_context: Any,
):
    """Adds a TCP port-forward via the ``Firewall`` capability and removes it on teardown.

    The internal-host IP is resolved from the target's
    ``data_plane_endpoint`` — a live ``ip_interface`` query for LAN
    devices (DHCP-assigned), inventory metadata for WAN devices. The
    yield-teardown is idempotent so an explicit ``operator removes ...``
    earlier in the scenario doesn't double-remove on scenario end.
    """
    cpe = get_cpe(vt_context)
    target = get_endpoint_by_role(vt_context, target_role)

    mapping = PortMapping(
        name=name,
        external_port=ext_port,
        protocol="tcp",
        internal_host=target.data_plane_endpoint.get_ipv4_addr(),
        internal_port=int_port,
    )
    cpe.firewall.add_port_mapping(mapping)

    # Capture undo target locally — vt_context may mutate by teardown time
    captured_cpe = cpe
    captured_name = name

    yield

    # Idempotent teardown WITHOUT swallowing real errors: check first,
    # remove only if still present. If the scenario removed it explicitly,
    # we skip; if SSH dropped or UCI commit fails, the exception bubbles up.
    still_present = any(
        m.name == captured_name for m in captured_cpe.firewall.list_port_mappings()
    )
    if still_present:
        captured_cpe.firewall.remove_port_mapping(captured_name)


@when(parsers.parse('the operator removes the port forward "{name}"'))
def operator_removes_port_forward(name: str, vt_context: Any) -> None:
    """Removes a previously-added port-forward by name via the ``Firewall`` capability."""
    cpe = get_cpe(vt_context)
    cpe.firewall.remove_port_mapping(name)


@when(
    parsers.parse(
        "the {role} issues an HTTP GET to the {target_role} via the CPE's WAN IP "
        "on port {port:d}"
    )
)
def role_http_gets_target_via_cpe_wan(
    role: str, target_role: str, port: int, vt_context: Any
) -> None:
    """*role* curls ``http://<cpe_wan_ip>:<port>/`` and records reachability.

    Semantic target is *target_role* (the LAN-side service the CPE is
    forwarding to), even though the curl URL uses the CPE's WAN IP. The
    Then step asserts on *target_role* by reading the recorded outcome.
    """
    actor = get_endpoint_by_role(vt_context, role)
    wan_ip = get_cpe(vt_context).wan_endpoint.get_ipv4_addr()
    # Verify target_role is a bound role so reachability is meaningful
    _require_role(vt_context, target_role)

    reachable = actor.http_client.curl(wan_ip, protocol="http", port=port)
    vt_context.last_http_target = target_role
    vt_context.last_http_reachable = reachable


# ============================================================================
# Egress-deny rule steps (UC-CPE-FW-03)
# ============================================================================
#
# The rule lives on the CPE's PacketFilter ``FORWARD`` chain (the standard
# iptables chain name per the ``testprotocols.packet_filter`` contract); it
# drops traffic from ``<role>``'s data-plane IP to ``<target_role>``'s
# data-plane IP. The driver translates the standard chain into whatever
# vendor primitive it needs — the step def stays transport-agnostic. Rule
# name is deterministic
# (``deny_<role>_to_<target_role>``) so the explicit remove step and the
# yield-teardown can both find it.


def _egress_deny_rule_name(role: str, target_role: str) -> str:
    return f"deny_{role}_to_{target_role}"


@when(
    parsers.parse(
        "the admin adds an egress deny rule for the {role} to the {target_role}"
    )
)
def admin_adds_egress_deny_rule(role: str, target_role: str, vt_context: Any):
    """Adds a LAN→WAN drop rule on the CPE's PacketFilter and removes it on teardown.

    Source and destination CIDRs are resolved from each device's
    ``data_plane_endpoint`` so the rule matches the actual flow, not a
    hardcoded address. Idempotent teardown via ``list_rules`` — if the
    scenario removed the rule explicitly, the teardown no-ops; real
    failures (SSH lost, UCI commit failed) propagate.
    """
    cpe = get_cpe(vt_context)
    actor = get_endpoint_by_role(vt_context, role)
    target = get_endpoint_by_role(vt_context, target_role)

    src_ip = actor.data_plane_endpoint.get_ipv4_addr()
    dst_ip = target.data_plane_endpoint.get_ipv4_addr()
    rule_name = _egress_deny_rule_name(role, target_role)
    chain = "FORWARD"

    rule = FirewallRule(
        name=rule_name,
        action="deny",
        protocol="any",
        src_cidr=f"{src_ip}/32",
        dst_cidr=f"{dst_ip}/32",
        dst_port="any",
    )
    cpe.firewall.add_rule(chain, rule)

    captured_cpe = cpe
    captured_chain = chain
    captured_name = rule_name

    yield

    still_present = any(
        r.name == captured_name
        for r in captured_cpe.firewall.list_rules(captured_chain)
    )
    if still_present:
        captured_cpe.firewall.remove_rule(captured_chain, captured_name)


@when(
    parsers.parse(
        "the admin removes the egress deny rule for the {role} to the {target_role}"
    )
)
def admin_removes_egress_deny_rule(
    role: str, target_role: str, vt_context: Any
) -> None:
    """Removes the egress-deny rule named ``deny_<role>_to_<target_role>``."""
    cpe = get_cpe(vt_context)
    cpe.firewall.remove_rule("FORWARD", _egress_deny_rule_name(role, target_role))


# ============================================================================
# Reboot lifecycle steps (UC-CPE-FW-05)
# ============================================================================


@when("the operator reboots the CPE")
def operator_reboots_the_cpe(vt_context: Any) -> None:
    """Issue a reboot via the ``DeviceLifecycle`` capability.

    The impl captures a wall-clock baseline *before* issuing the reboot
    command; the matching "returns to service within N seconds" step
    asserts via the ACS that ``last_boot_time`` is strictly later than
    that baseline, so a stale ACS record from before the reboot can't
    masquerade as success.
    """
    get_cpe(vt_context).device_lifecycle.reset()


@then(parsers.parse("the CPE returns to service within {timeout:d} seconds"))
def cpe_returns_to_service_within(timeout: int, vt_context: Any) -> None:
    """Block until the driver verifies the CPE has returned to service.

    Stays agnostic about *how* the driver verifies — the cpe-gateway
    impl polls the ACS for a post-reboot Boot Inform, but a generic
    Linux driver might poll SSH and check ``uptime``, a vendor CLI
    driver might watch its own provisioning state, etc. Raises
    ``TimeoutError`` if recovery is not confirmed within *timeout*
    seconds, failing the scenario explicitly per the UC's "no silent
    hang" minimal guarantee.
    """
    get_cpe(vt_context).device_lifecycle.wait_for_boot(timeout_s=timeout)


@then(
    parsers.parse(
        "the {role} recovers its LAN network connectivity within {timeout:d} seconds"
    )
)
def role_recovers_lan_connectivity_within(
    role: str, timeout: int, vt_context: Any
) -> None:
    """Poll *role*'s data-plane endpoint until it reports a non-empty IPv4.

    The CPE reboot drops the LAN container's DHCP lease; even after the
    CPE's management plane reports ready, the LAN client may take a few
    more seconds to re-lease and route. Without this gate, the very next
    data-plane probe in the scenario could race the lease re-acquisition
    and report a spurious failure.
    """
    actor = get_endpoint_by_role(vt_context, role)
    wait_for_endpoint_ready(actor.data_plane_endpoint, timeout_s=timeout)
