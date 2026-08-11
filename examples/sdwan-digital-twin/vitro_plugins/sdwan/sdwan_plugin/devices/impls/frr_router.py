"""FRR-based Router and SD-WAN policy capability implementations."""

from __future__ import annotations

import json
import logging
import re
from time import sleep

from testprotocols.models.wan_edge import (
    AppFlow,
    LinkHealthReport,
    LinkStatus,
    PathMetrics,
    RouteEntry,
    SLAPolicy,
    TrafficShapingRule,
)
from testprotocols.models.firewall import FirewallRule
from testprotocols.models.sdwan_appliance import BgpConfig, BgpPeerStatus, BgpSessionState, RuleProtocol, StaticRoute, UplinkSelectionRule, UplinkSelectionSettings

logger = logging.getLogger(__name__)


class LinuxFrrRouterImpl:
    """Concrete Router (reads) + WanLinkAdmin (link up/down) implementation
    compiled against LinuxSdwanRouter — one object satisfies both protocols."""

    def __init__(self, device) -> None:
        self._device = device

    def get_wan_interface_status(self) -> dict[str, LinkStatus]:
        """Return status of all WAN interfaces using ``ip -j addr show``."""
        device = self._device
        output = device.execute_command("ip -j addr show")
        try:
            data = json.loads(device._extract_json(output))
        except json.JSONDecodeError:
            logger.warning(
                "Could not parse 'ip -j addr show' on %s, falling back",
                device.device_name,
            )
            return self._get_wan_interface_status_fallback()
        result: dict[str, LinkStatus] = {}
        for entry in data:
            ifname = entry.get("ifname", "")
            if ifname in device._physical_to_logical:
                label = device._physical_to_logical[ifname]
                state = entry.get("operstate", "UNKNOWN").lower()
                # Treat "unknown" as up (common for veth pairs)
                if state not in ("up", "down"):
                    state = "up" if state == "unknown" else "down"
                ip_addr = ""
                for addr_info in entry.get("addr_info", []):
                    if addr_info.get("family") == "inet":
                        ip_addr = addr_info.get("local", "")
                        break
                result[label] = LinkStatus(
                    name=label, state=state, ip_address=ip_addr
                )
        return result

    def _get_wan_interface_status_fallback(self) -> dict[str, LinkStatus]:
        """Fallback using is_link_up + get_interface_ipv4addr."""
        device = self._device
        result = {}
        for label, iface in device._wan_interfaces.items():
            up = device.is_link_up(iface)
            ip_addr = device.get_interface_ipv4addr(iface) if up else ""
            result[label] = LinkStatus(
                name=label,
                state="up" if up else "down",
                ip_address=ip_addr,
            )
        return result

    def get_active_wan_interface(self, flow_dst: str | None = None) -> str | None:
        """Return label of the active WAN path using ``ip route get``, or
        ``None`` if there is no active path.

        Per the ``Router`` contract, "no active uplink" (here: FRR has no route
        to ``dst`` — every uplink down / routes withdrawn) is an expected state
        and returns ``None``. A persistent unparseable response is a different,
        genuine fault and still raises.

        When flow_dst is set, simulates LAN-originated traffic (from
        flow_src via lan_interface) so PBR policies are applied.
        """
        device = self._device
        dst = flow_dst or "8.8.8.8"
        cmd = f"ip -o route get {dst}"
        if device._lan_interface and flow_dst:
            cmd += f" iif {device._lan_interface} from {device._flow_src}"
        for attempt in range(3):
            output = device.execute_command(cmd)
            if "Network is unreachable" in output:
                return None
            match = re.search(r"dev\s+(\S+)", output)
            if match:
                physical = match.group(1)
                return device._physical_to_logical.get(physical, physical)
            logger.debug(
                "ip route get parse miss (attempt %d/3): %r",
                attempt + 1,
                output,
            )
            sleep(0.05)
        raise ValueError(f"No route to {dst} on {device.device_name}")

    def bring_wan_up(self, label: str) -> None:
        """Admin-up a WAN interface and wait for FRR convergence."""
        device = self._device
        iface = device._to_physical(label)
        device.set_link_state(iface, "up")
        logger.info("Brought %s (%s) UP on %s", label, iface, device.device_name)

    def bring_wan_down(self, label: str) -> None:
        """Admin-down a WAN interface."""
        device = self._device
        iface = device._to_physical(label)
        device.set_link_state(iface, "down")
        logger.info("Brought %s (%s) DOWN on %s", label, iface, device.device_name)

    def get_wan_path_metrics(self) -> dict[str, PathMetrics]:
        """Return per-link quality metrics via ping probes.

        Pings each WAN gateway and parses the summary line manually
        (no ``jc`` dependency).
        """
        device = self._device
        result: dict[str, PathMetrics] = {}
        for label, gateway in device._wan_gateways.items():
            if label not in device._wan_interfaces:
                continue
            physical = device._wan_interfaces[label]
            output = device.execute_command(
                f"ping -c 5 -W 2 {gateway} 2>/dev/null || echo '100% packet loss'"
            )
            # Parse loss from "X% packet loss"
            loss_match = re.search(r"(\d+(?:\.\d+)?)%\s+packet loss", output)
            loss = float(loss_match.group(1)) if loss_match else 100.0
            # Parse rtt from "rtt min/avg/max/mdev = A/B/C/D ms"
            rtt_match = re.search(
                r"rtt min/avg/max/mdev\s*=\s*"
                r"([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)\s*ms",
                output,
            )
            if rtt_match:
                avg_rtt = float(rtt_match.group(2))
                mdev = float(rtt_match.group(4))
            else:
                avg_rtt = 0.0
                mdev = 0.0
            result[label] = PathMetrics(
                latency_ms=avg_rtt,
                jitter_ms=mdev,
                loss_percent=loss,
                link_name=physical,
            )
        return result

    def get_link_health(self, wan_label: str) -> LinkHealthReport:
        """Return link health from the SLA probe status file."""
        device = self._device
        try:
            output = device.execute_command(
                "cat /tmp/sla_status.json 2>/dev/null || echo '{}'"
            )
            data = json.loads(device._extract_json(output))
            link = data.get(wan_label, {})
            if not link:
                return LinkHealthReport(
                    state="unknown",
                    route_installed=False,
                    avg_rtt_ms=None,
                    jitter_ms=None,
                    loss_percent=0.0,
                    sla_compliant=False,
                )
            state = link.get("state", "unknown")
            return LinkHealthReport(
                state=state,
                route_installed=link.get("route_installed", False),
                avg_rtt_ms=link.get("avg_rtt_ms"),
                jitter_ms=link.get("jitter_ms"),
                loss_percent=link.get("loss_percent", 0.0),
                sla_compliant=(state == "up"),
            )
        except Exception:
            return LinkHealthReport(
                state="unknown",
                route_installed=False,
                avg_rtt_ms=None,
                jitter_ms=None,
                loss_percent=0.0,
                sla_compliant=False,
            )

    def get_telemetry(self) -> dict:
        """Return device telemetry (uptime, CPU, memory) from /proc."""
        device = self._device
        result: dict = {}
        # Uptime
        try:
            uptime_out = device.execute_command("cat /proc/uptime")
            m = re.search(r"(\d+\.\d+)\s+\d+\.\d+", uptime_out)
            result["uptime_seconds"] = float(m.group(1)) if m else 0.0
        except Exception:
            result["uptime_seconds"] = 0.0
        # CPU
        try:
            stat_out = device.execute_command("cat /proc/stat")
            for line in stat_out.splitlines():
                if line.startswith("cpu "):
                    fields = line.split()
                    if len(fields) >= 5:
                        user = float(fields[1])
                        nice = float(fields[2])
                        sys_ = float(fields[3])
                        idle = float(fields[4])
                        total = user + nice + sys_ + idle
                        result["cpu_load_percent"] = (
                            (user + nice + sys_) / total * 100 if total > 0 else 0.0
                        )
                    break
        except Exception:
            result["cpu_load_percent"] = 0.0
        # Memory
        try:
            mem_out = device.execute_command("cat /proc/meminfo")
            mem_total = mem_avail = 0
            for line in mem_out.splitlines():
                if line.startswith("MemTotal:"):
                    mem_total = int(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    mem_avail = int(line.split()[1])
            result["mem_used_percent"] = (
                (1 - mem_avail / mem_total) * 100 if mem_total > 0 else 0.0
            )
        except Exception:
            result["mem_used_percent"] = 0.0
        return result

    def get_routing_table(self) -> list[RouteEntry]:
        """Return routing table from ``ip -j route show``."""
        device = self._device
        output = device.execute_command("ip -j route show")
        try:
            routes = json.loads(device._extract_json(output))
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"Could not parse 'ip -j route show' output: {output}"
            ) from exc
        result: list[RouteEntry] = []
        for r in routes:
            dst = r.get("dst", "0.0.0.0/0")
            if dst == "default":
                dst = "0.0.0.0/0"
            result.append(
                RouteEntry(
                    destination=dst,
                    gateway=r.get("gateway", ""),
                    interface=r.get("dev", ""),
                    metric=int(r.get("metric", 0)),
                )
            )
        return result


class LinuxSdwanPolicyImpl:
    """Concrete SdwanPolicyManager template compiled against LinuxSdwanRouter."""

    def __init__(self, device) -> None:
        self._device = device
        self._uplink_selection: list[UplinkSelectionRule] = []
        self._active_active_vpn = False

    def apply_policy(self, policy: dict) -> None:
        """Apply PBR policy via FRR pbr-map, and optionally DSCP marking."""
        device = self._device
        name = policy.get("name", "pbr-policy")
        match_cfg = policy.get("match", {})
        action_cfg = policy.get("action", {})
        prefer_wan = action_cfg.get("prefer_wan")
        set_dscp = action_cfg.get("set_dscp")

        if not prefer_wan and set_dscp is None:
            raise ValueError(
                "policy.action must contain at least 'prefer_wan' or 'set_dscp'"
            )

        dst_prefix = match_cfg.get("dst_prefix", "0.0.0.0/0")
        if dst_prefix == "any":
            dst_prefix = "0.0.0.0/0"

        if prefer_wan:
            gateway = device._wan_gateways.get(prefer_wan)
            if not gateway:
                raise ValueError(
                    f"wan_gateways[{prefer_wan!r}] not configured; "
                    "cannot apply policy"
                )
            cmds = [
                "configure terminal",
                f"no pbr-map {name}",
                f"pbr-map {name} seq 10",
                f" match dst-ip {dst_prefix}",
                f" set nexthop {gateway}",
                " exit",
                f"interface {device._lan_interface}",
                " no pbr-policy",
                f" pbr-policy {name}",
                " exit",
                "exit",
            ]
            device._run_vtysh(cmds)

        if set_dscp is not None:
            device._apply_dscp_marking(name, match_cfg, int(set_dscp))

    def remove_policy(self, name: str) -> None:
        """Remove PBR policy via FRR vtysh and any DSCP mangle rules."""
        device = self._device
        cmds = [
            "configure terminal",
            f"interface {device._lan_interface}",
            " no pbr-policy",
            " exit",
            f"no pbr-map {name}",
            "exit",
        ]
        device._run_vtysh(cmds)
        device.execute_command(
            f'iptables -t mangle -S POSTROUTING | grep "bf_{name}_dscp" | '
            f"sed 's/-A/-D/' | while read rule; do iptables -t mangle $rule; done"
        )

    def configure_sla_policy(self, policy: SLAPolicy) -> None:
        """Delegate to device-level SLA policy management."""
        self._device.configure_sla_policy(policy)

    def remove_sla_policy(self, name: str) -> None:
        """Delegate to device-level SLA policy management."""
        self._device.remove_sla_policy(name)

    def set_uplink_selection(self, rules: list[UplinkSelectionRule]) -> None:
        """Apply typed steering via the existing PBR machinery (thin translation).

        The twin has a single steering surface, so ``scope`` does not change
        the mechanics; ``performance_class`` records intent only — failover on
        this substrate comes from routing convergence plus the device-level
        SLA machinery. The pbr-map translation currently supports a single
        active rule matched on ``dst_cidr`` (the same limitation as
        ``apply_policy``); richer matches and multi-rule composition are
        follow-up work in this example.
        """
        if len(rules) > 1:
            raise NotImplementedError(
                "the pbr-map translation supports a single active steering rule"
            )
        for rule in rules:
            m = rule.match
            if (m.src_cidr, m.src_port, m.dst_port) != ("any", "any", "any") or (
                m.protocol is not RuleProtocol.ANY
            ):
                raise NotImplementedError(
                    "twin steering supports dst_cidr-only matches today"
                )
        for old in self._uplink_selection:
            self.remove_policy(old.name)
        for rule in rules:
            self.apply_policy(
                {
                    "name": rule.name,
                    "match": {"dst_prefix": rule.match.dst_cidr},
                    "action": {"prefer_wan": rule.preferred_uplink},
                }
            )
        self._uplink_selection = list(rules)

    def get_uplink_selection(self) -> list[UplinkSelectionRule]:
        """Return the rules applied via ``set_uplink_selection`` (in order)."""
        return list(self._uplink_selection)

    def apply_firewall_rule(self, rule: FirewallRule) -> None:
        """Apply firewall rule via iptables.

        L7 fields (application, application_category) are not supported
        (no DPI engine). If set, a warning is logged and the rule is
        applied using only L3/L4 match criteria.
        """
        device = self._device
        if rule.application or rule.application_category:
            logger.warning(
                "%s: L7 fields (application=%r, application_category=%r) "
                "ignored -- LinuxSdwanRouter has no DPI engine. "
                "Rule %r applied with L3/L4 match only.",
                device.device_name,
                rule.application,
                rule.application_category,
                rule.name,
            )
        chain = "INPUT" if rule.dst_cidr != "any" else "FORWARD"
        action_map = {"allow": "ACCEPT", "deny": "DROP", "alert": "LOG"}
        target = action_map.get(rule.action, "DROP")
        cmd_parts = [f"iptables -A {chain}"]
        if rule.protocol != "any":
            cmd_parts.append(f"-p {rule.protocol}")
        if rule.src_cidr != "any":
            cmd_parts.append(f"-s {rule.src_cidr}")
        if rule.dst_cidr != "any":
            cmd_parts.append(f"-d {rule.dst_cidr}")
        if rule.dst_port != "any" and rule.protocol in ("tcp", "udp"):
            cmd_parts.append(f"--dport {rule.dst_port}")
        if rule.log:
            log_cmd = (
                " ".join(cmd_parts) + f' -j LOG --log-prefix "BF_{rule.name}: "'
            )
            device.execute_command(log_cmd)
        cmd_parts.append(f"-j {target}")
        cmd_parts.append(f'-m comment --comment "bf_{rule.name}"')
        device.execute_command(" ".join(cmd_parts))

    def remove_firewall_rule(self, name: str) -> None:
        """Remove iptables rules matching the boardfarm comment tag."""
        device = self._device
        for chain in ("INPUT", "FORWARD", "OUTPUT"):
            device.execute_command(
                f'iptables -S {chain} | grep "bf_{name}" | '
                f"sed 's/-A/-D/' | while read rule; do iptables $rule; done"
            )

    def get_firewall_rules(self) -> list[FirewallRule]:
        """Read back boardfarm-managed iptables rules."""
        device = self._device
        rules: list[FirewallRule] = []
        for chain in ("INPUT", "FORWARD"):
            output = device.execute_command(
                f"iptables -S {chain} 2>/dev/null || true"
            )
            for line in output.strip().splitlines():
                if "bf_" not in line:
                    continue
                name_match = re.search(r'"bf_(.+?)"', line)
                if not name_match:
                    continue
                name = name_match.group(1)
                target_match = re.search(r"-j\s+(ACCEPT|DROP|LOG)", line)
                target = target_match.group(1) if target_match else "DROP"
                action_map = {
                    "ACCEPT": "allow",
                    "DROP": "deny",
                    "LOG": "alert",
                }
                proto_match = re.search(r"-p\s+(\S+)", line)
                src_match = re.search(r"-s\s+(\S+)", line)
                dst_match = re.search(r"-d\s+(\S+)", line)
                dport_match = re.search(r"--dport\s+(\S+)", line)
                log_prefix = f"BF_{name}:" in line
                rules.append(
                    FirewallRule(
                        name=name,
                        action=action_map.get(target, "deny"),
                        protocol=(proto_match.group(1) if proto_match else "any"),
                        src_cidr=(src_match.group(1) if src_match else "any"),
                        dst_cidr=(dst_match.group(1) if dst_match else "any"),
                        dst_port=(dport_match.group(1) if dport_match else "any"),
                        log=log_prefix,
                    )
                )
        return rules

    def get_application_flows(
        self,
        since_s: int = 60,
        app_filter: str | None = None,
    ) -> list[AppFlow]:
        """LinuxSdwanRouter has no DPI engine."""
        return []

    def get_traffic_shaping_rules(self) -> list[TrafficShapingRule]:
        """Read back DSCP marking rules from iptables mangle table."""
        device = self._device
        output = device.execute_command(
            "iptables -t mangle -S POSTROUTING 2>/dev/null || true"
        )
        rules: list[TrafficShapingRule] = []
        for line in output.strip().splitlines():
            if "bf_" not in line or "_dscp" not in line:
                continue
            name_match = re.search(r'"bf_(.+?)_dscp"', line)
            dscp_match = re.search(r"--set-dscp\s+(\d+)", line)
            if not name_match or not dscp_match:
                continue
            match_dict: dict[str, str] = {}
            dst_match = re.search(r"-d\s+(\S+)", line)
            src_match = re.search(r"-s\s+(\S+)", line)
            proto_match = re.search(r"-p\s+(\S+)", line)
            dport_match = re.search(r"--dport\s+(\S+)", line)
            if dst_match:
                match_dict["dst_prefix"] = dst_match.group(1)
            if src_match:
                match_dict["src_prefix"] = src_match.group(1)
            if proto_match:
                match_dict["protocol"] = proto_match.group(1)
            if dport_match:
                match_dict["dst_port"] = dport_match.group(1)
            rules.append(
                TrafficShapingRule(
                    name=name_match.group(1),
                    match=match_dict,
                    dscp_tag=int(dscp_match.group(1)),
                )
            )
        return rules

    def _uplink_from_route(self, out: str) -> str:
        for label, gateway in self._device._wan_gateways.items():
            if f"via {gateway}" in out:
                return label
        raise RuntimeError(
            f"default route {out!r} does not traverse a known WAN gateway "
            f"({self._device._wan_gateways})"
        )

    def get_default_uplink(self) -> str:
        """Map the live default route's gateway back to its WAN label.

        With an ECMP (multipath) default route the first matching WAN
        label in ``_wan_gateways`` order is reported.
        """
        out = self._device.execute_command("ip route show default")
        return self._uplink_from_route(out)

    def set_default_uplink(self, uplink: str) -> None:
        """Point the default route at *uplink*'s gateway (rules untouched)."""
        gateway = self._device._wan_gateways.get(uplink)
        if not gateway:
            raise ValueError(
                f"unknown uplink {uplink!r}; have {sorted(self._device._wan_gateways)}"
            )
        self._device.execute_command(f"ip route replace default via {gateway}")

    def get_sla_policies(self) -> list[SLAPolicy]:
        """Read-back of the device-level SLA policy store."""
        return list(self._device._sla_policies.values())

    def get_uplink_selection_settings(self) -> UplinkSelectionSettings:
        """Snapshot the twin's scalar uplink-selection settings.

        Load balancing is inferred from a multipath default route;
        ``active_active_vpn`` is the recorded intent flag — the twin has
        no overlay tunnels.
        """
        out = self._device.execute_command("ip route show default")
        return UplinkSelectionSettings(
            default_uplink=self._uplink_from_route(out),
            load_balancing_enabled=out.count("nexthop") > 1,
            active_active_vpn=self._active_active_vpn,
        )

    def set_active_active_vpn(self, enabled: bool) -> None:
        """Record intent only — the twin has no overlay tunnels (cf.
        ``performance_class`` handling in ``set_uplink_selection``)."""
        self._active_active_vpn = enabled


class LinuxStaticRoutesImpl:
    """Concrete StaticRoutes implementation — FRR vtysh ``ip route``.

    FRR stores no route names, so a name -> ``StaticRoute`` dict is the
    per-entry CRUD handle and ``list_static_routes`` serves the config view
    from it. ``add_static_route`` with an existing name removes the old
    prefix/next-hop pair before installing the new one (idempotent by name).
    """

    def __init__(self, device) -> None:
        self._device = device
        self._routes: dict[str, StaticRoute] = {}

    def add_static_route(self, route: StaticRoute) -> None:
        cmds = ["configure terminal"]
        old = self._routes.get(route.name)
        if old is not None:
            cmds.append(f"no ip route {old.destination_cidr} {old.next_hop}")
        cmds.append(f"ip route {route.destination_cidr} {route.next_hop}")
        cmds.append("exit")
        self._device._run_vtysh(cmds)
        self._routes[route.name] = route

    def remove_static_route(self, name: str) -> None:
        route = self._routes.get(name)
        if route is None:
            raise KeyError(f"no static route named {name!r}")
        self._device._run_vtysh(
            [
                "configure terminal",
                f"no ip route {route.destination_cidr} {route.next_hop}",
                "exit",
            ]
        )
        del self._routes[name]

    def list_static_routes(self) -> list[StaticRoute]:
        return list(self._routes.values())


_FRR_BGP_STATE: dict[str, BgpSessionState] = {
    "idle": BgpSessionState.IDLE,
    "connect": BgpSessionState.CONNECT,
    "active": BgpSessionState.ACTIVE,
    "opensent": BgpSessionState.OPEN_SENT,
    "openconfirm": BgpSessionState.OPEN_CONFIRM,
    "established": BgpSessionState.ESTABLISHED,
}


class LinuxBgpImpl:
    """Concrete Bgp implementation — FRR vtysh ``router bgp``.

    ``set_bgp_config`` is whole-replace: any previously configured
    ``router bgp`` block is torn down before the new one is installed.
    ``get_bgp_config`` returns the stored config (running-config parsing is
    deferred); before any set it reports a disabled default. Operational
    reads parse FRR's JSON show commands via the device's JSON-extraction
    helper.
    """

    def __init__(self, device) -> None:
        self._device = device
        self._config: BgpConfig | None = None

    def set_bgp_config(self, config: BgpConfig) -> None:
        cmds = ["configure terminal"]
        old = self._config
        if old is not None and old.enabled:
            cmds.append(f"no router bgp {old.as_number}")
        if config.enabled:
            cmds.append(f"router bgp {config.as_number}")
            for neighbor in config.neighbors:
                cmds.append(
                    f" neighbor {neighbor.peer_ip} remote-as {neighbor.remote_as}"
                )
            if config.advertised_networks:
                cmds.append(" address-family ipv4 unicast")
                for network in config.advertised_networks:
                    cmds.append(f"  network {network}")
                cmds.append(" exit-address-family")
            cmds.append(" exit")
        cmds.append("exit")
        self._device._run_vtysh(cmds)
        self._config = config

    def get_bgp_config(self) -> BgpConfig:
        if self._config is None:
            return BgpConfig(enabled=False, as_number=0)
        return self._config

    def get_bgp_neighbors(self) -> list[BgpPeerStatus]:
        device = self._device
        output = device.execute_command(
            "vtysh -c 'show bgp ipv4 unicast summary json'"
        )
        data = json.loads(device._extract_json(output))
        peers = (data.get("ipv4Unicast") or {}).get("peers") or {}
        out: list[BgpPeerStatus] = []
        for ip, info in peers.items():
            raw_state = str(info.get("state", "")).lower()
            prefixes = info.get("pfxRcd")
            out.append(
                BgpPeerStatus(
                    peer_ip=ip,
                    remote_as=int(info.get("remoteAs", 0)),
                    state=_FRR_BGP_STATE.get(raw_state, BgpSessionState.UNKNOWN),
                    prefixes_received=prefixes if isinstance(prefixes, int) else None,
                )
            )
        return out

    def get_learned_routes(self) -> list[RouteEntry]:
        device = self._device
        output = device.execute_command("vtysh -c 'show ip route bgp json'")
        data = json.loads(device._extract_json(output))
        routes: list[RouteEntry] = []
        for prefix, entries in data.items():
            for entry in entries:
                nexthop = (entry.get("nexthops") or [{}])[0]
                routes.append(
                    RouteEntry(
                        destination=prefix,
                        gateway=str(nexthop.get("ip", "")),
                        interface=str(nexthop.get("interfaceName", "")),
                        metric=int(entry.get("metric", 0)),
                    )
                )
        return routes
