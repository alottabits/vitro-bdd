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

import re
from typing import Any

from testprotocols.models.firewall import FirewallRule, PortMapping

# Map abstract chain identifiers to UCI src/dest zone pairs.
#
# The ``testprotocols.packet_filter`` contract names chains by the standard
# iptables identifiers (``INPUT`` / ``OUTPUT`` / ``FORWARD``). UCI doesn't
# model those directly — it carves filtering by zone pair instead. We
# translate the standard names into UCI's wildcard form (``src='*'`` /
# ``dest='*'``) so a single rule applies regardless of which zones the
# traffic traverses; the rule's ``src_cidr`` / ``dst_cidr`` still scope it
# to the exact flow the caller cares about.
#
# The ``wan-lan`` / ``lan-wan`` keys are retained as plugin-local aliases
# for tests that want to pin a specific zone pair, but step defs should
# stick to the protocol-standard chains.
_CHAIN_SRC_DEST: dict[str, tuple[str, str]] = {
    "INPUT": ("*", ""),
    "OUTPUT": ("", "*"),
    "FORWARD": ("*", "*"),
    "wan-lan": ("wan", "lan"),
    "lan-wan": ("lan", "wan"),
}

# FirewallRule.action ↔ UCI target value.
_ACTION_TO_UCI: dict[str, str] = {
    "allow": "ACCEPT",
    "deny": "DROP",
    "reject": "REJECT",
    "log": "LOG",
}
_UCI_TO_ACTION = {v: k for k, v in _ACTION_TO_UCI.items()}


class UciFirewall:
    """packet_filter + firewall surface over UCI / fw4 on prplOS.

    Implements ``testprotocols.firewall.FirewallWhiteBox`` (which extends
    ``Firewall`` which extends ``PacketFilter``). Tasks 16–18 fill in
    the bodies in three groups: rule administration, port mappings,
    counters/whitebox dumps.
    """

    def __init__(self, device: Any) -> None:
        self._device = device

    # ---- internal helpers -------------------------------------------
    def _exec(self, cmd: str) -> str:
        # Strip carriage returns so multiline regexes anchored on ``$``
        # match — the console returns CRLF line endings.
        return self._device.execute_command(cmd).replace("\r", "")

    def _commit_and_reload(self) -> None:
        self._exec("uci commit firewall")
        self._exec("fw4 reload")

    # ---- PacketFilter surface (Task 16) ------------------------------
    def add_rule(self, chain: str, rule: FirewallRule, position=None) -> None:
        """Add a packet-filter rule to a chain.

        ``chain`` is one of the standard iptables identifiers ``INPUT`` /
        ``OUTPUT`` / ``FORWARD`` per the ``PacketFilter`` contract; the
        plugin-local ``wan-lan`` / ``lan-wan`` aliases are also accepted
        for tests that want to pin a specific UCI zone pair. Empty
        src/dest entries are skipped so INPUT- and OUTPUT-style rules
        don't end up with stray empty fields in the ``uci show``
        output. Wildcard fields (src_cidr=0.0.0.0/0, dst_cidr=0.0.0.0/0,
        dst_port='any', protocol='any') are omitted for the same reason.
        """
        src, dest = _CHAIN_SRC_DEST.get(chain, (chain, ""))
        target = _ACTION_TO_UCI.get(rule.action, rule.action.upper())

        self._exec("uci add firewall rule")
        self._exec(f"uci set firewall.@rule[-1].name='{rule.name}'")
        if src:
            self._exec(f"uci set firewall.@rule[-1].src='{src}'")
        if dest:
            self._exec(f"uci set firewall.@rule[-1].dest='{dest}'")
        if rule.src_cidr and rule.src_cidr != "0.0.0.0/0":
            self._exec(f"uci set firewall.@rule[-1].src_ip='{rule.src_cidr}'")
        if rule.dst_cidr and rule.dst_cidr != "0.0.0.0/0":
            self._exec(f"uci set firewall.@rule[-1].dest_ip='{rule.dst_cidr}'")
        if rule.dst_port and rule.dst_port != "any":
            self._exec(f"uci set firewall.@rule[-1].dest_port='{rule.dst_port}'")
        if rule.protocol and rule.protocol != "any":
            self._exec(f"uci set firewall.@rule[-1].proto='{rule.protocol}'")
        self._exec(f"uci set firewall.@rule[-1].target='{target}'")
        self._commit_and_reload()

    def list_rules(self, chain: str) -> list[FirewallRule]:
        """Parse `uci show firewall` and return FirewallRule per `=rule` section.

        The ``chain`` argument is not used for filtering: prplOS / UCI
        doesn't store the chain on the rule object — chain comes from
        the src/dest zones. For now we return every rule and let
        callers filter; revisit if a UC actually needs per-chain reads.
        """
        out = self._exec("uci show firewall")
        # UCI section names can be named (``foo``) or anonymous
        # (``@rule[0]``); the latter contains ``@``, ``[``, and ``]``
        # which ``\w`` excludes. Match both forms explicitly.
        section_re = re.compile(r"^firewall\.(@?\w+(?:\[\d+\])?)=rule$", re.MULTILINE)
        attrs_re = re.compile(
            r"^firewall\.(@?\w+(?:\[\d+\])?)\.(\w+)='([^']*)'$", re.MULTILINE
        )

        sections = section_re.findall(out)
        attrs: dict[tuple[str, str], str] = {
            (s, k): v for s, k, v in attrs_re.findall(out)
        }

        return [
            FirewallRule(
                name=attrs.get((s, "name"), ""),
                action=_UCI_TO_ACTION.get(attrs.get((s, "target"), ""), "deny"),
                protocol=attrs.get((s, "proto"), "any"),
                src_cidr=attrs.get((s, "src_ip"), "0.0.0.0/0"),
                dst_cidr=attrs.get((s, "dest_ip"), "0.0.0.0/0"),
                dst_port=attrs.get((s, "dest_port"), "any"),
            )
            for s in sections
        ]

    def get_rule(self, chain: str, name: str) -> FirewallRule:
        for r in self.list_rules(chain):
            if r.name == name:
                return r
        raise KeyError(name)

    def remove_rule(self, chain: str, name: str) -> None:
        """Find the section whose .name=='<name>' and `uci delete` it."""
        out = self._exec("uci show firewall")
        m = re.search(
            rf"^firewall\.(@?\w+(?:\[\d+\])?)\.name='{re.escape(name)}'$",
            out,
            re.MULTILINE,
        )
        if not m:
            raise KeyError(name)
        section = m.group(1)
        self._exec(f"uci delete firewall.{section}")
        self._commit_and_reload()

    def flush_chain(self, chain: str) -> None:
        for rule in self.list_rules(chain):
            if rule.name:
                self.remove_rule(chain, rule.name)

    def set_default_policy(self, chain: str, policy: str) -> None:
        """`uci set firewall.@defaults[0].<chain>='<policy>'`.

        ``chain`` here is the UCI defaults attribute name ('input',
        'output', 'forward') — not one of the wan-lan/lan-wan abstract
        identifiers used by add_rule. Per testprotocols.packet_filter,
        the same method name covers both; the policy applies to a UCI
        defaults attribute.
        """
        self._exec(f"uci set firewall.@defaults[0].{chain}='{policy}'")
        self._commit_and_reload()

    def get_default_policy(self, chain: str) -> str:
        return self._exec(f"uci get firewall.@defaults[0].{chain}").strip()

    def get_rule_counters(self, chain, name):
        raise NotImplementedError("Task 18 — counters; deferred unless a UC needs them")

    # ---- Firewall surface (port-forwarding, Task 17) -----------------
    def add_port_mapping(self, mapping: PortMapping) -> None:
        """Add an inbound port-forward via UCI `redirect` section.

        Convention: src='wan' (external traffic from the WAN zone),
        dest='lan' (internal LAN zone). The mapping's external_interface
        field is ignored — UCI redirect operates on zones, not interfaces.
        """
        self._exec("uci add firewall redirect")
        self._exec(f"uci set firewall.@redirect[-1].name='{mapping.name}'")
        self._exec("uci set firewall.@redirect[-1].src='wan'")
        self._exec(
            f"uci set firewall.@redirect[-1].src_dport='{mapping.external_port}'"
        )
        self._exec("uci set firewall.@redirect[-1].dest='lan'")
        self._exec(f"uci set firewall.@redirect[-1].dest_ip='{mapping.internal_host}'")
        self._exec(
            f"uci set firewall.@redirect[-1].dest_port='{mapping.internal_port}'"
        )
        if mapping.protocol:
            self._exec(f"uci set firewall.@redirect[-1].proto='{mapping.protocol}'")
        if not mapping.enabled:
            self._exec("uci set firewall.@redirect[-1].enabled='0'")
        self._commit_and_reload()

    def list_port_mappings(self) -> list[PortMapping]:
        out = self._exec("uci show firewall")
        # UCI section names can be named (``foo``) or anonymous
        # (``@redirect[0]``); the latter contains ``@``, ``[``, and ``]``
        # which ``\w`` excludes. Match both forms explicitly.
        section_re = re.compile(
            r"^firewall\.(@?\w+(?:\[\d+\])?)=redirect$", re.MULTILINE
        )
        attrs_re = re.compile(
            r"^firewall\.(@?\w+(?:\[\d+\])?)\.(\w+)='([^']*)'$", re.MULTILINE
        )
        sections = section_re.findall(out)
        attrs: dict[tuple[str, str], str] = {
            (s, k): v for s, k, v in attrs_re.findall(out)
        }

        def _int(key: tuple[str, str], default: int = 0) -> int:
            try:
                return int(attrs.get(key, default))
            except (TypeError, ValueError):
                return default

        return [
            PortMapping(
                name=attrs.get((s, "name"), ""),
                external_port=_int((s, "src_dport")),
                protocol=attrs.get((s, "proto"), "tcp"),
                internal_host=attrs.get((s, "dest_ip"), ""),
                internal_port=_int((s, "dest_port")),
                enabled=attrs.get((s, "enabled"), "1") != "0",
            )
            for s in sections
        ]

    def get_port_mapping(self, name: str) -> PortMapping:
        for m in self.list_port_mappings():
            if m.name == name:
                return m
        raise KeyError(name)

    def remove_port_mapping(self, name: str) -> None:
        out = self._exec("uci show firewall")
        m = re.search(
            rf"^firewall\.(@?\w+(?:\[\d+\])?)\.name='{re.escape(name)}'$",
            out,
            re.MULTILINE,
        )
        if not m:
            raise KeyError(name)
        self._exec(f"uci delete firewall.{m.group(1)}")
        self._commit_and_reload()

    def set_port_mapping_enabled(self, name: str, enabled: bool) -> None:
        out = self._exec("uci show firewall")
        m = re.search(
            rf"^firewall\.(@?\w+(?:\[\d+\])?)\.name='{re.escape(name)}'$",
            out,
            re.MULTILINE,
        )
        if not m:
            raise KeyError(name)
        flag = "1" if enabled else "0"
        self._exec(f"uci set firewall.{m.group(1)}.enabled='{flag}'")
        self._commit_and_reload()

    def set_dmz_host(self, host):
        raise NotImplementedError("DMZ host: deferred unless a UC needs it")

    def get_dmz_host(self):
        raise NotImplementedError("DMZ host: deferred unless a UC needs it")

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
