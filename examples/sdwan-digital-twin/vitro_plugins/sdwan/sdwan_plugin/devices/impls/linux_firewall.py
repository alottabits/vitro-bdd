"""Linux-based NAT and Conntrack capability implementations."""

from __future__ import annotations

import re
from testprotocols.models.firewall import (
    Connection,
    ConntrackStats,
    NatRule,
)


class LinuxNatImpl:
    """Concrete Nat template compiled against LinuxSdwanRouter.

    Uses iptables ``nat`` table for SNAT / DNAT / 1:1 rules. Each rule is
    comment-tagged ``bf_nat_<name>`` so reads can round-trip through the
    kernel; the authoritative registry is held in
    ``LinuxSdwanRouter._nat_rules`` so enable/disable round-trips cleanly.
    """

    def __init__(self, device) -> None:
        self._device = device

    _VALID_MODES = ("snat", "dnat", "1to1")

    # --- Helpers --------------------------------------------------

    def _validate(self, rule: NatRule) -> None:
        if rule.mode not in self._VALID_MODES:
            raise ValueError(
                f"Unknown NAT mode {rule.mode!r}; "
                f"expected one of {self._VALID_MODES}"
            )
        if rule.mode == "snat":
            if rule.translated_dst or rule.translated_port:
                raise ValueError(
                    "snat: translated_dst / translated_port must be empty"
                )
        elif rule.mode == "dnat":
            if not rule.translated_dst:
                raise ValueError("dnat: translated_dst is required")
            if rule.translated_src:
                raise ValueError("dnat: translated_src must be empty")
        elif rule.mode == "1to1":
            if not rule.translated_dst:
                raise ValueError("1to1: translated_dst is required")
            if rule.translated_port or rule.translated_src:
                raise ValueError(
                    "1to1: translated_src and translated_port must be empty"
                )

    def _install(self, rule: NatRule) -> None:
        for cmd in self._build_install_cmds(rule):
            self._device.execute_command(cmd)

    def _uninstall(self, name: str) -> None:
        device = self._device
        for chain in ("PREROUTING", "POSTROUTING", "OUTPUT"):
            device.execute_command(
                f"iptables -t nat -S {chain} 2>/dev/null | "
                f"grep \"bf_nat_{name}\" | sed 's/-A/-D/' | "
                "while read r; do iptables -t nat $r; done"
            )

    def _build_install_cmds(self, rule: NatRule) -> list[str]:
        tag = f'-m comment --comment "bf_nat_{rule.name}"'
        match = []
        if rule.protocol and rule.protocol != "any":
            match.append(f"-p {rule.protocol}")
        if rule.src_cidr:
            match.append(f"-s {rule.src_cidr}")
        if rule.dst_cidr:
            match.append(f"-d {rule.dst_cidr}")
        if rule.dst_port and rule.protocol in ("tcp", "udp"):
            match.append(f"--dport {rule.dst_port}")
        match_s = " ".join(match)
        iface = rule.interface
        if rule.mode == "snat":
            if rule.translated_src:
                target = f"-j SNAT --to-source {rule.translated_src}"
            else:
                target = "-j MASQUERADE"
            return [
                f"iptables -t nat -A POSTROUTING -o {iface} "
                f"{match_s} {target} {tag}".strip()
            ]
        if rule.mode == "dnat":
            dst = rule.translated_dst
            if rule.translated_port:
                dst = f"{dst}:{rule.translated_port}"
            target = f"-j DNAT --to-destination {dst}"
            return [
                f"iptables -t nat -A PREROUTING -i {iface} "
                f"{match_s} {target} {tag}".strip()
            ]
        # 1to1: NETMAP both directions on the configured interface
        return [
            f"iptables -t nat -A PREROUTING -i {iface} -d {rule.dst_cidr} "
            f"-j NETMAP --to {rule.translated_dst} {tag}".strip(),
            f"iptables -t nat -A POSTROUTING -o {iface} "
            f"-s {rule.translated_dst} "
            f"-j NETMAP --to {rule.dst_cidr} {tag}".strip(),
        ]

    # --- Lifecycle ------------------------------------------------

    def add_nat_rule(self, rule: NatRule) -> None:
        device = self._device
        if rule.name in device._nat_rules:
            raise ValueError(f"NAT rule {rule.name!r} already exists")
        self._validate(rule)
        device._nat_rules[rule.name] = rule
        if rule.enabled:
            self._install(rule)

    def remove_nat_rule(self, name: str) -> None:
        device = self._device
        if name not in device._nat_rules:
            raise KeyError(name)
        rule = device._nat_rules[name]
        if rule.enabled:
            self._uninstall(name)
        del device._nat_rules[name]

    def list_nat_rules(self, mode: str | None = None) -> list[NatRule]:
        if mode is not None and mode not in self._VALID_MODES:
            raise ValueError(
                f"Unknown NAT mode {mode!r}; "
                f"expected one of {self._VALID_MODES + (None,)}"
            )
        rules = list(self._device._nat_rules.values())
        if mode is None:
            return rules
        return [r for r in rules if r.mode == mode]

    def get_nat_rule(self, name: str) -> NatRule:
        device = self._device
        if name not in device._nat_rules:
            raise KeyError(name)
        return device._nat_rules[name]

    def set_nat_rule_enabled(self, name: str, enabled: bool) -> None:
        device = self._device
        if name not in device._nat_rules:
            raise KeyError(name)
        rule = device._nat_rules[name]
        if rule.enabled == enabled:
            return
        if enabled:
            self._install(rule)
        else:
            self._uninstall(name)
        device._nat_rules[name] = NatRule(
            name=rule.name,
            mode=rule.mode,
            interface=rule.interface,
            protocol=rule.protocol,
            src_cidr=rule.src_cidr,
            dst_cidr=rule.dst_cidr,
            dst_port=rule.dst_port,
            translated_src=rule.translated_src,
            translated_dst=rule.translated_dst,
            translated_port=rule.translated_port,
            enabled=enabled,
        )

    def flush_nat_rules(self) -> None:
        device = self._device
        for name, rule in list(device._nat_rules.items()):
            if rule.enabled:
                self._uninstall(name)
        device._nat_rules.clear()

    def get_nat_rule_counters(self, name: str) -> tuple[int, int]:
        device = self._device
        if name not in device._nat_rules:
            raise KeyError(name)
        packets = bytes_ = 0
        for chain in ("PREROUTING", "POSTROUTING", "OUTPUT"):
            output = device.execute_command(
                f"iptables -t nat -L {chain} -nvx 2>/dev/null || true"
            )
            for line in output.splitlines():
                if f"bf_nat_{name}" not in line:
                    continue
                cols = line.split()
                if len(cols) >= 2:
                    try:
                        packets += int(cols[0])
                        bytes_ += int(cols[1])
                    except ValueError:
                        continue
        return (packets, bytes_)


class LinuxConntrackImpl:
    """Concrete Conntrack template compiled against LinuxSdwanRouter.

    Reads use ``conntrack`` CLI when available and ``/proc`` files for
    aggregate counters. The container image must include
    ``conntrack-tools`` (apt: ``conntrack``) for write operations
    (drop / flush / per-flow lookup); read-only ``get_stats`` and
    ``get_max_connections`` work from ``/proc`` alone.
    """

    def __init__(self, device) -> None:
        self._device = device

    _VALID_PROTO = ("tcp", "udp", "icmp")

    # --- Stats ----------------------------------------------------

    def get_stats(self) -> ConntrackStats:
        device = self._device
        count = self._read_int(
            "/proc/sys/net/netfilter/nf_conntrack_count", default=0
        )
        max_ = self._read_int("/proc/sys/net/netfilter/nf_conntrack_max", default=0)
        inserted = deleted = drops = early_drops = invalid = restarts = None
        output = device.execute_command("conntrack -S 2>/dev/null || true")
        if output.strip():
            # ``conntrack -S`` prints per-CPU counters; sum them.
            inserted = self._sum_counter(output, "insert")
            deleted = self._sum_counter(output, "delete")
            drops = self._sum_counter(output, "drop")
            early_drops = self._sum_counter(output, "early_drop")
            invalid = self._sum_counter(output, "invalid")
            restarts = self._sum_counter(output, "search_restart")
        return ConntrackStats(
            count=count,
            max=max_,
            inserted=inserted,
            deleted=deleted,
            drops=drops,
            early_drops=early_drops,
            invalid=invalid,
            search_restarts=restarts,
        )

    def _read_int(self, path: str, default: int) -> int:
        output = self._device.execute_command(
            f"cat {path} 2>/dev/null || echo {default}"
        )
        for line in output.splitlines():
            line = line.strip()
            if line.isdigit():
                return int(line)
        return default

    @staticmethod
    def _sum_counter(output: str, key: str) -> int:
        total = 0
        for m in re.finditer(rf"\b{key}=(\d+)\b", output):
            total += int(m.group(1))
        return total

    # --- Listing --------------------------------------------------

    def list_connections(
        self,
        *,
        protocol: str | None = None,
        src_ip: str | None = None,
        dst_ip: str | None = None,
        dst_port: int | None = None,
        state: str | None = None,
    ) -> list[Connection]:
        if protocol is not None and protocol not in self._VALID_PROTO:
            raise ValueError(
                f"Unknown protocol {protocol!r}; "
                f"expected one of {self._VALID_PROTO}"
            )
        cmd = ["conntrack -L -o save 2>/dev/null"]
        if protocol:
            cmd.append(f"-p {protocol}")
        if src_ip:
            cmd.append(f"--orig-src {src_ip}")
        if dst_ip:
            cmd.append(f"--orig-dst {dst_ip}")
        if dst_port is not None:
            cmd.append(f"--orig-port-dst {dst_port}")
        output = self._device.execute_command(" ".join(cmd) + " || true")
        connections = [
            conn
            for conn in (
                self._parse_save_line(line) for line in output.splitlines()
            )
            if conn is not None
        ]
        if state is not None:
            connections = [c for c in connections if c.state == state]
        return connections

    def count_connections(
        self,
        *,
        protocol: str | None = None,
        state: str | None = None,
    ) -> int:
        return len(self.list_connections(protocol=protocol, state=state))

    def get_connection(
        self,
        protocol: str,
        src_ip: str,
        dst_ip: str,
        src_port: int | None,
        dst_port: int | None,
    ) -> Connection:
        results = self.list_connections(
            protocol=protocol,
            src_ip=src_ip,
            dst_ip=dst_ip,
            dst_port=dst_port,
        )
        for conn in results:
            if conn.src_port == src_port and conn.dst_port == dst_port:
                return conn
        raise KeyError(
            f"No flow {protocol} {src_ip}:{src_port} -> {dst_ip}:{dst_port}"
        )

    @staticmethod
    def _parse_save_line(line: str) -> Connection | None:
        # Example: "-A tcp -s 10.0.0.2 -d 8.8.8.8 --sport 51234 --dport 443
        #           --state ESTABLISHED --timeout 432000 -u ASSURED -j ACCEPT"
        line = line.strip()
        if not line or not line.startswith("-A"):
            return None
        tokens = line.split()
        proto = tokens[1] if len(tokens) > 1 else "unknown"
        kv: dict[str, str] = {}
        i = 2
        while i < len(tokens):
            tok = tokens[i]
            if (
                tok.startswith("-")
                and i + 1 < len(tokens)
                and not tokens[i + 1].startswith("-")
            ):
                kv[tok] = tokens[i + 1]
                i += 2
            else:
                i += 1
        try:
            src_port: int | None = int(kv["--sport"]) if "--sport" in kv else None
            dst_port: int | None = int(kv["--dport"]) if "--dport" in kv else None
        except ValueError:
            return None
        return Connection(
            protocol=proto,
            src_ip=kv.get("-s", ""),
            dst_ip=kv.get("-d", ""),
            src_port=src_port,
            dst_port=dst_port,
            state=kv.get("--state", kv.get("-u", "")),
            timeout_seconds=int(kv.get("--timeout", "0") or 0),
            bytes_orig=0,
            bytes_reply=0,
            packets_orig=0,
            packets_reply=0,
        )

    # --- Per-flow administration ---------------------------------

    def drop_connection(
        self,
        protocol: str,
        src_ip: str,
        dst_ip: str,
        src_port: int | None,
        dst_port: int | None,
    ) -> None:
        # Verify the flow exists first so we can raise KeyError per contract.
        self.get_connection(protocol, src_ip, dst_ip, src_port, dst_port)
        cmd = [
            f"conntrack -D -p {protocol}",
            f"--orig-src {src_ip}",
            f"--orig-dst {dst_ip}",
        ]
        if src_port is not None:
            cmd.append(f"--orig-port-src {src_port}")
        if dst_port is not None:
            cmd.append(f"--orig-port-dst {dst_port}")
        self._device.execute_command(" ".join(cmd))

    def flush_connections(self) -> None:
        self._device.execute_command("conntrack -F")

    # --- Table-size limit ----------------------------------------

    def set_max_connections(self, max_connections: int) -> None:
        if max_connections < 1:
            raise ValueError("max_connections must be >= 1")
        self._device.execute_command(
            f"sysctl -w net.netfilter.nf_conntrack_max={max_connections}"
        )

    def get_max_connections(self) -> int:
        return self._read_int("/proc/sys/net/netfilter/nf_conntrack_max", default=0)
