"""Firewall step definitions for UC-CPE-FW-01..05 (cpe-gateway example).

Per the use cases' Traceability section, these scenarios use raw
``execute_command`` on CPE/LAN/WAN devices plus the ``Firewall`` /
``PacketFilter`` Protocol surface directly. Coordination operations
(e.g. clearing operator-added port mappings) live in
``testoperations.firewall``.

Device discovery follows the location-based pattern: each inventory
device declares ``network_location``; the role-table Background step
binds inventory devices to scenario role names by location (first by
inventory name, deterministic).
"""

from __future__ import annotations

import datetime
from typing import Any, cast

from pytest_bdd import given, parsers, then, when
from testoperations.firewall import reset_to_factory_default
from testprotocols.devices.cpe import CpeDevice
from vitro.devices.base_devices import VitroDevice


# ============================================================================
# Helpers
# ============================================================================


def get_device_by_role(vt_context: Any, role: str) -> Any:
    """Return the device bound to *role* in the role-table Background step."""
    if not hasattr(vt_context, role):
        raise ValueError(
            f"Role {role!r} not bound to a device. "
            f"Available roles on vt_context: "
            f"{[a for a in dir(vt_context) if not a.startswith('_')]}"
        )
    return getattr(vt_context, role)


def cpe_wan_ip(cpe: CpeDevice) -> str:
    """Discover the CPE's WAN-side IPv4 address via the IpInterface capability.

    Reads the WAN interface name from the inventory entry on ``VitroDevice``
    (driver-side metadata), then calls the typed IpInterface capability to
    resolve the live address.
    """
    wan_iface = cast(VitroDevice, cpe).config["wan_iface"]
    return cpe.ip_interface.get_interface_ipv4addr(wan_iface)


def _target_ip(device: VitroDevice) -> str:
    """Return the data-plane IPv4 a peer would use to reach *device*.

    Prefers the inventory's ``ipv4_addr`` (data-plane address used inside the
    simulated network) over ``ipaddr`` (often the management bridge).
    """
    ip = device.config.get("ipv4_addr") or device.config.get("ipaddr")
    if not ip:
        raise AssertionError(
            f"Device {device.device_name!r} has no ipv4_addr or ipaddr in inventory"
        )
    return ip


# ============================================================================
# Background / Setup
# ============================================================================


@given("the CPE is in its factory-default firewall state")
def cpe_factory_default_state(device_manager: Any, vt_context: Any) -> None:
    """Discover the CPE and reset its firewall to factory-default state."""
    cpe = device_manager.get_device_by_type(CpeDevice)
    vt_context.cpe = cpe
    reset_to_factory_default(cpe.firewall)


@given("the following devices are required for this use case:")
def discover_devices_by_location(
    device_manager: Any,
    vt_context: Any,
    datatable: list[list[str]],
) -> None:
    """Bind each (role, network_location) row to a distinct device on vt_context.

    Devices are sourced from inventory entries whose ``network_location`` field
    matches the row's location. Matching devices are sorted by inventory name
    and assigned to roles in row order — a second role at the same location
    gets the next name. The CPE itself is reachable via ``vt_context.cpe``,
    bound earlier in the factory-default step.

    Also records ``vt_context.scenario_start_time`` for any later log-window
    queries.
    """
    all_devices = device_manager.get_devices_by_type(VitroDevice).values()
    assigned_names: set[str] = set()

    for row in datatable[1:]:  # skip header row
        role, location = row[0], row[1]
        candidates = sorted(
            (
                d
                for d in all_devices
                if d.config.get("network_location") == location
                and d.device_name not in assigned_names
            ),
            key=lambda d: d.device_name,
        )
        if not candidates:
            raise AssertionError(
                f"No inventory device at network_location={location!r} available "
                f"for role={role!r}. Already assigned: {sorted(assigned_names)}."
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
# `test-components/wan` and `test-components/lan` images on :80. The
# scenario asserts reachability, not a specific status code — a 403
# (lighttpd default with no index) still proves the LAN→CPE→WAN path is
# functional, which is the egress-unaffected guarantee the UC cares about.


@when(parsers.parse("the {role} probes the CPE's WAN IP on port {port:d}"))
def role_probes_cpe_wan_port(role: str, port: int, vt_context: Any) -> None:
    """*role* runs a TCP connect probe against the CPE's WAN IP:port.

    Stores ``vt_context.last_probe_rc`` (0 = reachable, non-zero = denied).
    """
    actor = get_device_by_role(vt_context, role)
    wan_ip = cpe_wan_ip(vt_context.cpe)
    output = actor.execute_command(f"(nc -z -w 5 {wan_ip} {port}; echo PROBE_RC=$?)")
    rc_tokens = [tok for tok in output.split() if tok.startswith("PROBE_RC=")]
    if not rc_tokens:
        raise AssertionError(f"PROBE_RC marker missing from probe output: {output!r}")
    vt_context.last_probe_rc = int(rc_tokens[-1].split("=", 1)[1])
    vt_context.last_probe_target = ("cpe_wan", wan_ip, port)


@then("the CPE denies the connection")
def cpe_denies_connection(vt_context: Any) -> None:
    """Assert the most recent probe did NOT establish a connection."""
    rc = getattr(vt_context, "last_probe_rc", None)
    if rc is None:
        raise AssertionError("No prior probe recorded; cannot assess denial.")
    assert rc != 0, (
        f"Expected CPE to deny the probe (non-zero RC), got RC=0 (connection "
        f"established) for target {vt_context.last_probe_target!r}."
    )


@when(parsers.parse("the {role} issues an HTTP GET to the {target_role}"))
def role_http_gets_target(role: str, target_role: str, vt_context: Any) -> None:
    """*role* curls ``http://<target_role's data-plane IP>/`` (port 80) and records status."""
    actor = get_device_by_role(vt_context, role)
    target = get_device_by_role(vt_context, target_role)
    target_ip = _target_ip(target)
    output = actor.execute_command(
        f'(curl -s -o /dev/null -w "HTTP_CODE=%{{http_code}}\\n" '
        f"--max-time 10 http://{target_ip}/)"
    )
    code_tokens = [tok for tok in output.split() if tok.startswith("HTTP_CODE=")]
    if not code_tokens:
        raise AssertionError(f"HTTP_CODE marker missing from output: {output!r}")
    vt_context.last_http_target = target_role
    vt_context.last_http_status = int(code_tokens[-1].split("=", 1)[1])


@then(parsers.parse("the {target_role} is reachable"))
def target_is_reachable(target_role: str, vt_context: Any) -> None:
    """Assert the last HTTP GET hit *target_role* and got any HTTP response.

    A non-zero HTTP status (200, 403, 404, etc.) means the TCP+HTTP round-trip
    completed end-to-end; that's the egress-works guarantee the UC asserts.
    HTTP_CODE=0 means curl could not establish a connection at all.
    """
    last_target = getattr(vt_context, "last_http_target", None)
    last_status = getattr(vt_context, "last_http_status", None)
    if last_target is None or last_status is None:
        raise AssertionError("No prior HTTP GET recorded; cannot assess reachability.")
    assert last_target == target_role, (
        f"Last HTTP GET was to {last_target!r}, not {target_role!r}."
    )
    assert last_status != 0, (
        f"Expected {target_role!r} to be reachable (any HTTP status > 0), "
        f"got HTTP_CODE=0 (curl could not connect)."
    )
