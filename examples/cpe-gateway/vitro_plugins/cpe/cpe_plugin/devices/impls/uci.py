"""UCI / fw4 implementations for the RPi prplOS CPE.

Phase 3 Task 15 ships only the stubs (every method raises
NotImplementedError pointing at the task that fills it). Tasks 16–19
port the actual UCI command sequences from
``boardfarm/boardfarm3/devices/rpiprplos_cpe.py`` (class
``RPiPrplOSSW``) — adapting from boardfarm's pexpect+ubus pattern to
vitro's ``device.execute_command`` over the serial console.

Per the console-only scope addendum the test code drives the CPE
exclusively via these UCI helpers; there is no parallel TR-069 route
in this scope.
"""

from __future__ import annotations

from typing import Any


class UciFirewall:
    """packet_filter + firewall surface over UCI / fw4 on prplOS.

    Implements ``testprotocols.firewall.FirewallWhiteBox`` (which extends
    ``Firewall`` which extends ``PacketFilter``). Tasks 16–18 fill in
    the bodies in three groups: rule administration, port mappings,
    counters/whitebox dumps.
    """

    def __init__(self, device: Any) -> None:
        self._device = device

    # ---- PacketFilter surface (Task 16) ------------------------------
    def add_rule(self, chain, rule, position=None):
        raise NotImplementedError("Task 16")

    def list_rules(self, chain):
        raise NotImplementedError("Task 16")

    def get_rule(self, chain, name):
        raise NotImplementedError("Task 16")

    def remove_rule(self, chain, name):
        raise NotImplementedError("Task 16")

    def flush_chain(self, chain):
        raise NotImplementedError("Task 16")

    def set_default_policy(self, chain, policy):
        raise NotImplementedError("Task 16")

    def get_default_policy(self, chain):
        raise NotImplementedError("Task 16")

    def get_rule_counters(self, chain, name):
        raise NotImplementedError("Task 18 — counters; deferred unless a UC needs them")

    # ---- Firewall surface (port-forwarding, Task 17) -----------------
    def add_port_mapping(self, mapping):
        raise NotImplementedError("Task 17")

    def list_port_mappings(self):
        raise NotImplementedError("Task 17")

    def get_port_mapping(self, name):
        raise NotImplementedError("Task 17")

    def remove_port_mapping(self, name):
        raise NotImplementedError("Task 17")

    def set_port_mapping_enabled(self, name, enabled):
        raise NotImplementedError("Task 17")

    def set_dmz_host(self, host):
        raise NotImplementedError("Task 17 — DMZ; deferred unless a UC needs it")

    def get_dmz_host(self):
        raise NotImplementedError("Task 17 — DMZ; deferred unless a UC needs it")

    # ---- FirewallWhiteBox surface (kernel dump helpers) --------------
    def get_kernel_iptables_dump(self):
        raise NotImplementedError("Task 18 — whitebox")

    def get_nftables_ruleset(self):
        raise NotImplementedError("Task 18 — whitebox")


class UciFirewallZones:
    """firewall_zones surface over UCI on prplOS (Task 19, conditional).

    Whether this gets a real implementation depends on whether any UC
    needs zone-based policy reads. UC-CPE-FW-01 may use it for the
    LAN→WAN default-deny check; if it ends up only reading the global
    defaults, Task 19 can stay as stubs.
    """

    def __init__(self, device: Any) -> None:
        self._device = device

    def create_zone(self, zone):
        raise NotImplementedError("Task 19")

    def delete_zone(self, name):
        raise NotImplementedError("Task 19")

    def list_zones(self):
        raise NotImplementedError("Task 19")

    def get_zone(self, name):
        raise NotImplementedError("Task 19")

    def add_zone_interface(self, zone_name, interface):
        raise NotImplementedError("Task 19")

    def remove_zone_interface(self, zone_name, interface):
        raise NotImplementedError("Task 19")

    def add_zone_network(self, zone_name, cidr):
        raise NotImplementedError("Task 19")

    def remove_zone_network(self, zone_name, cidr):
        raise NotImplementedError("Task 19")

    def set_zone_defaults(self, zone_name, input=None, forward=None, output=None):
        raise NotImplementedError("Task 19")

    def set_forwarding(self, src_zone, dst_zone, action):
        raise NotImplementedError("Task 19")

    def list_forwarding(self):
        raise NotImplementedError("Task 19")
