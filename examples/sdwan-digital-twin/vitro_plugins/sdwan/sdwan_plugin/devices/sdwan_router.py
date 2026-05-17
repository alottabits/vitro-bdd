"""Linux SD-WAN router device implementation.

Ported from boardfarm3.devices.linux_sdwan_router.LinuxSDWANRouter.
Implements Router template (composition model) using FRR + Linux kernel networking.

Reference: /home/rjvisser/projects/req-tst/boardfarm/boardfarm3/devices/linux_sdwan_router.py
"""

from __future__ import annotations

import base64
import json
import logging
import re
import subprocess
from argparse import Namespace
from ipaddress import IPv4Address
from time import sleep

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect

from . import _linux_iface as _iface
from ._connect import close_console, open_console
from testprotocols.models.firewall import (
    Connection,
    ConntrackStats,
    FirewallRule,
    NatRule,
)
from testprotocols.models.wan_edge import (
    AppFlow,
    LinkHealthReport,
    LinkStatus,
    PathMetrics,
    RouteEntry,
    SLAPolicy,
    TrafficShapingRule,
)

logger = logging.getLogger(__name__)

_FRR_ROUTE_INSTALL_RETRIES = 3
_FRR_ROUTE_VERIFY_DELAY_S = 2
_FRR_POLL_INTERVAL_S = 2


class LinuxSdwanRouter(VitroDevice):
    """Linux router with FRR + StrongSwan acting as SD-WAN DUT.

    Config expects:
        wan_interfaces: dict mapping label -> interface name (e.g. {"wan1": "eth-wan1"})
        wan_gateways: dict mapping label -> gateway IP (e.g. {"wan1": "10.10.1.2"})
        wan_metrics: dict mapping label -> route metric (e.g. {"wan1": 10})
        lan_interface: LAN interface name (e.g. "eth-lan")
        flow_src: source IP for policy route lookups (e.g. "192.168.10.10")
        sla_defaults: dict with SLA thresholds and probe parameters
    """

    device_type = "linux_sdwan_router"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._wan_interfaces: dict[str, str] = config.get("wan_interfaces", {})
        self._wan_gateways: dict[str, str] = config.get("wan_gateways", {})
        self._wan_metrics: dict[str, int] = config.get("wan_metrics", {})

        # Reverse lookup: physical interface name -> logical WAN label
        self._physical_to_logical: dict[str, str] = {
            v: k for k, v in self._wan_interfaces.items()
        }

        # LAN interface and flow source for ip route get queries
        self._lan_interface: str = config.get("lan_interface", "eth-lan")
        self._flow_src: str = config.get("flow_src", "192.168.10.10")

        # SLA monitoring state
        self._sla_policies: dict[str, SLAPolicy] = {}
        self._sla_bindings: dict[str, str] = {}  # wan_label -> policy_name
        self._sla_monitoring_active: bool = False
        self._probe_interval_ms: int = 100
        self._failover_threshold: int = 3
        self._recovery_threshold: int = 5

        # Syslog state
        self._syslog_server: str | None = None
        self._syslog_port: int = 514
        self._syslog_roles: list[str] = []

        # NAT registry (logical name -> NatRule). Each entry is installed in
        # iptables -t nat as a comment-tagged rule (or pair, for 1to1) when
        # enabled, and removed when disabled. Reads round-trip from this dict.
        self._nat_rules: dict[str, NatRule] = {}

        # Template instances (composition model)
        self.routing = self._RouterImpl(self)
        self.sdwan_policy = self._SdwanPolicyImpl(self)
        self.nat = self._NatImpl(self)
        self.conntrack = self._ConntrackImpl(self)
        # SdwanRouterDevice archetype additionally requires ip_interface and
        # pcap capability namespaces. Wrapped over LinuxDevice's native
        # methods so the driver structurally satisfies SdwanRouterDevice.
        self.ip_interface = self._IpInterfaceImpl(self)
        self.pcap = self._PcapCaptureImpl(self)

    def _to_physical(self, label: str) -> str:
        """Resolve WAN label to physical interface name."""
        iface = self._wan_interfaces.get(label)
        if iface is None:
            msg = (
                f"Unknown WAN label {label!r}. Available: {list(self._wan_interfaces)}"
            )
            raise ValueError(msg)
        return iface

    # ------------------------------------------------------------------
    # File transfer helpers
    # ------------------------------------------------------------------

    def _write_file_to_device(self, content: str, remote_path: str) -> None:
        """Write content to a file on the device via base64 chunked transfer.

        Heredocs do not work reliably through pexpect execute_command, so we
        encode the content as base64, send it in 300-char chunks via printf,
        then decode on the device.
        """
        encoded = base64.b64encode(content.encode()).decode()
        dir_path = remote_path.rsplit("/", 1)[0] if "/" in remote_path else "."
        self.execute_command(f"mkdir -p {dir_path}")
        self.execute_command("rm -f /tmp/_bf_transfer.b64")
        for i in range(0, len(encoded), 300):
            chunk = encoded[i : i + 300]
            self.execute_command(f"printf '%s' '{chunk}' >> /tmp/_bf_transfer.b64")
        self.execute_command(f"base64 -d /tmp/_bf_transfer.b64 > {remote_path}")
        self.execute_command("rm -f /tmp/_bf_transfer.b64")

    @staticmethod
    def _extract_json(output: str) -> str:
        """Extract JSON array or object from output that may include command echo.

        Console output often echoes the command before the JSON payload.  This
        finds the first ``[`` or ``{`` and returns the complete balanced JSON
        value.
        """
        start = -1
        for i, ch in enumerate(output):
            if ch in ("[", "{"):
                start = i
                break
        if start == -1:
            return output
        openers = {"[": "]", "{": "}"}
        depth = 0
        for i in range(start, len(output)):
            ch = output[i]
            if ch in openers:
                depth += 1
            elif ch in ("]", "}"):
                depth -= 1
                if depth == 0:
                    return output[start : i + 1]
        return output[start:]

    # ------------------------------------------------------------------
    # FRR / vtysh helpers
    # ------------------------------------------------------------------

    def _run_vtysh(self, cmds: list[str]) -> None:
        """Run FRR vtysh commands by writing to a tempfile and piping to vtysh."""
        content = "\n".join(cmds) + "\n"
        self._write_file_to_device(content, "/tmp/vtysh_bf_cfg")
        self.execute_command("vtysh < /tmp/vtysh_bf_cfg")
        self.execute_command("rm -f /tmp/vtysh_bf_cfg")

    def _install_default_routes(self) -> None:
        """Install default routes for each WAN gateway via FRR staticd.

        Constructs vtysh commands from wan_gateways and wan_metrics config:
            ip route 0.0.0.0/0 <gateway> <metric>
        """
        if not self._wan_gateways:
            logger.warning(
                "%s: no wan_gateways configured, skipping route install",
                self.device_name,
            )
            return
        cmds = ["configure terminal"]
        for label, gateway in self._wan_gateways.items():
            if label not in self._wan_interfaces:
                continue
            metric = self._wan_metrics.get(label)
            route_cmd = f"ip route 0.0.0.0/0 {gateway}"
            if metric is not None:
                route_cmd += f" {metric}"
            cmds.append(route_cmd)
            logger.info(
                "Installing FRR static route on %s: %s",
                self.device_name,
                route_cmd,
            )
        cmds.append("exit")
        self._run_vtysh(cmds)

    def _install_default_routes_with_retry(self) -> None:
        """Install default routes, retrying if they do not appear in the kernel."""
        for attempt in range(1, _FRR_ROUTE_INSTALL_RETRIES + 1):
            self._install_default_routes()
            sleep(_FRR_ROUTE_VERIFY_DELAY_S)
            route_out = self.execute_command("ip route show default")
            if "default" in route_out:
                if attempt > 1:
                    logger.info(
                        "%s: default routes installed on attempt %d/%d",
                        self.device_name,
                        attempt,
                        _FRR_ROUTE_INSTALL_RETRIES,
                    )
                return
            logger.warning(
                "%s: default routes not visible (attempt %d/%d)",
                self.device_name,
                attempt,
                _FRR_ROUTE_INSTALL_RETRIES,
            )
        logger.error(
            "%s: failed to install default routes after %d attempts",
            self.device_name,
            _FRR_ROUTE_INSTALL_RETRIES,
        )

    # ------------------------------------------------------------------
    # SLA monitoring
    # ------------------------------------------------------------------

    def _build_sla_config(self) -> dict:
        """Build the JSON config dict for the SLA probe daemon."""
        links: dict = {}
        for label, policy_name in self._sla_bindings.items():
            policy = self._sla_policies[policy_name]
            gateway = self._wan_gateways.get(label)
            if not gateway:
                continue
            links[label] = {
                "gateway": gateway,
                "interface": self._wan_interfaces[label],
                "metric": self._wan_metrics.get(label, 0),
                "sla": {
                    "max_latency_ms": policy.max_latency_ms,
                    "max_jitter_ms": policy.max_jitter_ms,
                    "max_loss_percent": policy.max_loss_percent,
                },
            }
        return {
            "probe_interval_ms": self._probe_interval_ms,
            "window_size": 10,
            "failover_threshold": self._failover_threshold,
            "recovery_threshold": self._recovery_threshold,
            "links": links,
        }

    # ------------------------------------------------------------------
    # iptables helpers (shared by policy and firewall methods)
    # ------------------------------------------------------------------

    @staticmethod
    def _build_iptables_match(match_cfg: dict) -> str:
        """Build iptables match flags from a policy match dict."""
        parts: list[str] = []
        if match_cfg.get("protocol") and match_cfg["protocol"] != "any":
            parts.append(f"-p {match_cfg['protocol']}")
        if match_cfg.get("src_prefix") and match_cfg["src_prefix"] != "any":
            parts.append(f"-s {match_cfg['src_prefix']}")
        if match_cfg.get("dst_prefix") and match_cfg["dst_prefix"] != "any":
            dst = match_cfg["dst_prefix"]
            if dst != "0.0.0.0/0":
                parts.append(f"-d {dst}")
        if match_cfg.get("dst_port") and match_cfg["dst_port"] != "any":
            proto = match_cfg.get("protocol", "tcp")
            if proto in ("tcp", "udp"):
                parts.append(f"--dport {match_cfg['dst_port']}")
        if match_cfg.get("dscp") is not None:
            parts.append(f"-m dscp --dscp {match_cfg['dscp']}")
        return " ".join(parts)

    def _apply_dscp_marking(self, name: str, match_cfg: dict, dscp_value: int) -> None:
        """Apply DSCP marking via iptables mangle table."""
        ipt_match = self._build_iptables_match(match_cfg)
        self.execute_command(
            f"iptables -t mangle -A POSTROUTING {ipt_match} "
            f"-j DSCP --set-dscp {dscp_value} "
            f'-m comment --comment "bf_{name}_dscp"'
        )

    # ------------------------------------------------------------------
    # SLA policy management (device-level, manages probe daemon)
    # ------------------------------------------------------------------

    def configure_sla_policy(self, policy: SLAPolicy) -> None:
        """Define an SLA policy with quality thresholds.

        Storing the policy; the probe daemon is (re)started automatically
        during boot via ``_start_sla_from_env``.
        """
        self._sla_policies[policy.name] = policy
        logger.info(
            "%s: SLA policy %r configured (lat=%g jit=%g loss=%g%%)",
            self.device_name,
            policy.name,
            policy.max_latency_ms,
            policy.max_jitter_ms,
            policy.max_loss_percent,
        )

    def remove_sla_policy(self, name: str) -> None:
        """Remove an SLA policy and unbind it from all WAN links."""
        self._sla_policies.pop(name, None)
        labels_to_unbind = [
            label for label, pname in self._sla_bindings.items() if pname == name
        ]
        for label in labels_to_unbind:
            del self._sla_bindings[label]
        if self._sla_monitoring_active and not self._sla_bindings:
            self._stop_sla_monitoring()
        logger.info(
            "%s: SLA policy %r removed (unbound from %s)",
            self.device_name,
            name,
            labels_to_unbind,
        )

    # ------------------------------------------------------------------
    # Security log events
    # ------------------------------------------------------------------

    def get_security_log_events(self, since_s: int = 30) -> list[dict]:
        """Return security log entries (iptables LOG, journalctl)."""
        events: list[dict] = []
        try:
            out = self.execute_command(
                f"journalctl -u iptables --since '{since_s}s ago' "
                "--no-pager -o json 2>/dev/null || true"
            )
            for line in out.strip().splitlines():
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    msg = entry.get("MESSAGE", "")
                    if "DROP" in msg or "REJECT" in msg:
                        events.append(
                            {
                                "action": "block",
                                "src_ip": "",
                                "dst_port": 0,
                                "protocol": "tcp",
                                "timestamp": entry.get("__REALTIME_TIMESTAMP", ""),
                            }
                        )
                except json.JSONDecodeError:
                    pass
        except Exception:
            pass
        return events

    # ------------------------------------------------------------------
    # Syslog configuration
    # ------------------------------------------------------------------

    def configure_syslog(
        self,
        server: str,
        port: int = 514,
        roles: list[str] | None = None,
    ) -> None:
        """Configure rsyslog remote forwarding."""
        config_line = f"*.* @{server}:{port}"
        self._write_file_to_device(config_line, "/etc/rsyslog.d/50-boardfarm.conf")
        self.execute_command(
            "systemctl restart rsyslog 2>/dev/null "
            "|| service rsyslog restart 2>/dev/null || true"
        )
        self._syslog_server = server
        self._syslog_port = port
        self._syslog_roles = roles or ["firewall", "flows", "security"]
        logger.info(
            "%s: syslog configured -> %s:%d (roles=%s)",
            self.device_name,
            server,
            port,
            self._syslog_roles,
        )

    def get_syslog_settings(self) -> dict:
        """Read back current rsyslog remote forwarding config."""
        if not self._syslog_server:
            return {}
        return {
            "servers": [
                {
                    "host": self._syslog_server,
                    "port": self._syslog_port,
                    "roles": self._syslog_roles,
                }
            ]
        }

    # ------------------------------------------------------------------
    # Application-layer stubs (no DPI engine)
    # ------------------------------------------------------------------

    def get_application_categories(self) -> list[dict]:
        """LinuxSdwanRouter has no DPI engine."""
        return []

    def get_application_flows(
        self, since_s: int = 60, app_filter: str | None = None
    ) -> list[AppFlow]:
        """LinuxSdwanRouter has no DPI engine."""
        return []

    def _configure_default_sla(self, env_config: dict | None = None) -> None:
        """Configure SLA monitoring from environment config defaults.

        Reads ``sla_defaults`` from the device config (merged from
        environment.json) and creates a default SLA policy bound to all
        WAN links that have gateways.
        """
        defaults = {}
        if env_config:
            defaults = env_config.get("sla_defaults", {})
        if not defaults:
            defaults = {
                "max_latency_ms": 150,
                "max_jitter_ms": 30,
                "max_loss_percent": 10,
            }
        self._probe_interval_ms = defaults.get("probe_interval_ms", 100)
        self._failover_threshold = defaults.get("failover_threshold", 3)
        self._recovery_threshold = defaults.get("recovery_threshold", 5)
        policy = SLAPolicy(
            name="default",
            max_latency_ms=defaults.get("max_latency_ms", 150),
            max_jitter_ms=defaults.get("max_jitter_ms", 30),
            max_loss_percent=defaults.get("max_loss_percent", 10),
        )
        self._sla_policies[policy.name] = policy
        for label in self._wan_interfaces:
            if label in self._wan_gateways:
                self._sla_bindings[label] = "default"

    def _start_sla_monitoring(self) -> None:
        """Push config and start the SLA probe daemon on the device."""
        if not self._sla_bindings:
            logger.warning(
                "%s: no SLA bindings configured, skipping SLA monitoring start",
                self.device_name,
            )
            return
        config = self._build_sla_config()
        config_json = json.dumps(config, indent=2)
        config_path = "/etc/sdwan/sla_config.json"
        self._write_file_to_device(config_json, config_path)
        # Kill any existing probe, then start fresh
        self.execute_command("pkill -f sla_probe.py 2>/dev/null || true")
        self.execute_command(
            f"nohup python3 /opt/sdwan/sla_probe.py {config_path} "
            "> /var/log/sla_probe.log 2>&1 &"
        )
        sleep(0.3)
        pid_out = self.execute_command("pgrep -f sla_probe.py || true")
        has_pid = any(line.strip().isdigit() for line in pid_out.strip().splitlines())
        if not has_pid:
            log_out = self.execute_command(
                "tail -5 /var/log/sla_probe.log 2>/dev/null || true"
            )
            logger.error(
                "SLA probe daemon failed to start on %s. Log:\n%s",
                self.device_name,
                log_out,
            )
        else:
            self._sla_monitoring_active = True
            logger.info(
                "SLA probe daemon started on %s (links: %s)",
                self.device_name,
                list(self._sla_bindings),
            )

    def _stop_sla_monitoring(self) -> None:
        """Stop the SLA probe daemon."""
        self.execute_command("pkill -TERM -f sla_probe.py 2>/dev/null || true")
        self._sla_monitoring_active = False
        logger.info("SLA probe daemon stopped on %s", self.device_name)

    def _start_sla_from_env(self) -> None:
        """Read SLA defaults from device config and start monitoring.

        The ``sla_defaults`` dict comes from the environment config and
        is merged into the device config by the testbed plugin.
        """
        self._configure_default_sla(self._config)
        self._start_sla_monitoring()

    # ------------------------------------------------------------------
    # Public SLA monitoring controls
    # ------------------------------------------------------------------
    # Exposed so step-defs can observe and toggle the SLA probe daemon
    # (e.g. to simulate single-WAN operation where SLA-driven route
    # removal is undesirable).  The single-underscore variants above
    # remain the implementation; these public wrappers delegate.

    @property
    def is_sla_monitoring_active(self) -> bool:
        """Return ``True`` if the SLA probe daemon is currently running."""
        return self._sla_monitoring_active

    def start_sla_monitoring(self) -> None:
        """Public API: start the SLA probe daemon if not already running."""
        self._start_sla_monitoring()

    def stop_sla_monitoring(self) -> None:
        """Public API: stop the SLA probe daemon if currently running."""
        self._stop_sla_monitoring()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Container lifecycle (power cycle + readiness checks)
    # ------------------------------------------------------------------

    def _get_container_name(self) -> str | None:
        """Extract container name from config for docker exec / local_cmd."""
        name = self._config.get("container_name")
        if name:
            return name
        conn_cmd_raw: object = self._config.get("conn_cmd", [])
        conn_cmd: list[str] = conn_cmd_raw if isinstance(conn_cmd_raw, list) else []
        if not conn_cmd:
            return None
        parts = conn_cmd[0].split()
        if "exec" not in parts:
            return None
        idx = parts.index("exec") + 1
        while idx < len(parts) and parts[idx].startswith("-"):
            idx += 1
        return parts[idx] if idx < len(parts) else None

    def power_cycle(self) -> None:
        """Power cycle the device via docker restart.

        Disconnects, restarts the container, then retries _connect until
        success or 120s timeout. Guarantees clean state.
        """
        container = self._get_container_name()
        if not container:
            logger.warning(
                "%s: no container name found, skipping power cycle", self.device_name
            )
            return
        logger.info("Restarting container %s via docker restart", container)
        close_console(self._console)
        self._console = None
        subprocess.run(["docker", "restart", container], check=True)
        timeout_s = 120
        interval_s = 3
        elapsed = 0
        while elapsed < timeout_s:
            sleep(interval_s)
            elapsed += interval_s
            try:
                self._console = open_console(
                    self._config, self._cmdline_args, name=self.device_name
                )
                logger.info(
                    "Reconnected to %s after reboot (%ds)", self.device_name, elapsed
                )
                return
            except Exception as exc:
                logger.debug(
                    "Reconnect attempt failed (%ds/%ds): %s", elapsed, timeout_s, exc
                )
        raise RuntimeError(
            f"Failed to reconnect to {self.device_name} within {timeout_s}s after reboot"
        )

    def _wait_for_init_complete(self, timeout_s: int = 180) -> None:
        """Wait for the container init script to finish (PID 1 = sshd)."""
        elapsed = 0
        interval_s = 3
        while elapsed < timeout_s:
            out = self.execute_command("cat /proc/1/comm 2>/dev/null || echo UNKNOWN")
            if "sshd" in out:
                logger.info(
                    "Init complete on %s (PID 1 = sshd, %ds)", self.device_name, elapsed
                )
                return
            sleep(interval_s)
            elapsed += interval_s
        raise RuntimeError(
            f"Init script on {self.device_name} did not complete within {timeout_s}s"
        )

    def _wait_for_interfaces(self, timeout_s: int = 60) -> None:
        """Wait until LAN + all WAN interfaces are present."""
        required = {self._lan_interface} | set(self._wan_interfaces.values())
        elapsed = 0
        interval_s = 2
        while elapsed < timeout_s:
            out = self.execute_command("ip -o link show")
            present = set()
            for line in out.strip().splitlines():
                if ": " in line:
                    parts = line.split(": ", 2)
                    if len(parts) >= 2:
                        present.add(parts[1].split("@")[0])
            if required <= present:
                logger.info(
                    "Interfaces %s ready on %s", sorted(required), self.device_name
                )
                return
            sleep(interval_s)
            elapsed += interval_s
        raise RuntimeError(
            f"Interfaces {required} not ready on {self.device_name} within {timeout_s}s"
        )

    def _check_kernel_routes(self, wan_devs: set[str]) -> bool:
        """Return True if every WAN interface has at least one kernel route."""
        out = self.execute_command("ip route show 2>/dev/null || true")
        return all(f"dev {dev}" in out for dev in wan_devs)

    def _check_vtysh_rib(self) -> bool:
        """Return True if vtysh can query zebra's RIB with connected routes."""
        out = self.execute_command("vtysh -c 'show ip route connected' 2>&1 || true")
        return "directly connected" in out and "Cannot connect" not in out

    def _check_daemon(self, name: str) -> bool:
        """Return True if the named FRR daemon process is running."""
        marker = f"{name.upper()}_DAEMON_UP"
        out = self.execute_command(
            f"pgrep -x {name} >/dev/null 2>&1 && echo {marker} || echo {name.upper()}_DAEMON_DOWN"
        )
        return marker in out

    def _wait_for_frr(self, timeout_s: int = 45) -> None:
        """Wait for FRR control plane readiness, then install default routes.

        Polls 4 conditions simultaneously: kernel routes, vtysh RIB,
        mgmtd daemon, staticd daemon. Once all met, installs routes.
        """
        wan_devs = set(self._wan_interfaces.values())
        elapsed = 0
        while elapsed < timeout_s:
            routes_ok = self._check_kernel_routes(wan_devs)
            vtysh_ok = self._check_vtysh_rib()
            mgmtd_ok = self._check_daemon("mgmtd")
            staticd_ok = self._check_daemon("staticd")
            if routes_ok and vtysh_ok and mgmtd_ok and staticd_ok:
                break
            logger.debug(
                "%s waiting for FRR: routes=%s vtysh=%s mgmtd=%s staticd=%s (%ds/%ds)",
                self.device_name,
                routes_ok,
                vtysh_ok,
                mgmtd_ok,
                staticd_ok,
                elapsed,
                timeout_s,
            )
            sleep(_FRR_POLL_INTERVAL_S)
            elapsed += _FRR_POLL_INTERVAL_S
        else:
            missing = []
            if not routes_ok:
                missing.append("kernel routes")
            if not vtysh_ok:
                missing.append("vtysh RIB")
            if not mgmtd_ok:
                missing.append("mgmtd daemon")
            if not staticd_ok:
                missing.append("staticd daemon")
            raise RuntimeError(
                f"FRR not ready on {self.device_name} within {timeout_s}s: {', '.join(missing)}"
            )
        self._install_default_routes_with_retry()
        logger.info("FRR ready on %s, default routes installed", self.device_name)

    # ------------------------------------------------------------------
    # Vitro lifecycle hooks
    # ------------------------------------------------------------------

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Boot the SD-WAN router: power cycle, wait for readiness, install routes, start SLA.

        Follows the boardfarm3 boot sequence:
        1. Connect to device
        2. Power cycle (docker restart) for clean state
        3. Wait for interfaces (LAN + WANs present)
        4. Wait for init script completion (PID 1 = sshd)
        5. Wait for FRR readiness (kernel routes, vtysh, mgmtd, staticd)
        6. Install default routes via FRR staticd
        7. Start SLA monitoring from environment config
        """
        conn_type = self._config.get("connection_type", "authenticated_ssh")
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        if conn_type in ("local_cmd", "docker_exec"):
            self.power_cycle()
            self._wait_for_interfaces()
            self._wait_for_init_complete()
            self._wait_for_frr()
        else:
            # Non-container: just verify FRR and install routes
            output = self.execute_command("vtysh -c 'show version'", timeout=10)
            if "FRRouting" not in output:
                logger.warning("FRR may not be running on %s", self.device_name)
            self._install_default_routes_with_retry()
        self._start_sla_from_env()
        logger.info("%s booted successfully", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        """Verify WAN interfaces are up and routing table is populated."""
        for label, iface in self._wan_interfaces.items():
            if not self.is_link_up(iface):
                logger.warning("WAN interface %s (%s) is DOWN", label, iface)
        logger.info("%s configured", self.device_name)

    def close(self) -> None:
        """Stop SLA monitoring and disconnect from the router."""
        if self._sla_monitoring_active:
            try:
                self._stop_sla_monitoring()
            except Exception:
                pass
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

    def start_tcpdump(
        self,
        interface: str,
        port: str | None,
        output_file: str = "pkt_capture.pcap",
        filters: dict[str, str] | None = None,
        additional_filters: str | None = "",
    ) -> str:
        return _iface.start_tcpdump(
            self._require_console(),
            interface,
            port,
            output_file=output_file,
            filters=filters,
            additional_filters=additional_filters,
        )

    def stop_tcpdump(self, process_id: str) -> None:
        _iface.stop_tcpdump(self._require_console(), process_id)

    def tshark_read_pcap(
        self,
        fname: str,
        additional_args: str | None = None,
        timeout: int = 30,
        rm_pcap: bool = False,
    ) -> str:
        return _iface.tshark_read_pcap(
            self._require_console(), fname, additional_args, timeout, rm_pcap
        )

    # ------------------------------------------------------------------
    # Router template implementation (inner class)
    # ------------------------------------------------------------------

    class _RouterImpl:
        """Concrete Router template compiled against LinuxSdwanRouter."""

        def __init__(self, device: "LinuxSdwanRouter") -> None:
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

        def get_active_wan_interface(self, flow_dst: str | None = None) -> str:
            """Return label of the active WAN path using ``ip route get``.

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
                    raise ValueError(
                        f"No route to {dst} (Network is unreachable). "
                        "FRR may not have installed routes yet."
                    )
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

    # ------------------------------------------------------------------
    # SdwanPolicyManager template implementation (inner class)
    # ------------------------------------------------------------------

    class _SdwanPolicyImpl:
        """Concrete SdwanPolicyManager template compiled against LinuxSdwanRouter."""

        def __init__(self, device: "LinuxSdwanRouter") -> None:
            self._device = device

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

    # ------------------------------------------------------------------
    # NAT template
    # ------------------------------------------------------------------

    class _NatImpl:
        """Concrete Nat template compiled against LinuxSdwanRouter.

        Uses iptables ``nat`` table for SNAT / DNAT / 1:1 rules. Each rule is
        comment-tagged ``bf_nat_<name>`` so reads can round-trip through the
        kernel; the authoritative registry is held in
        ``LinuxSdwanRouter._nat_rules`` so enable/disable round-trips cleanly.
        """

        def __init__(self, device: "LinuxSdwanRouter") -> None:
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

    # ------------------------------------------------------------------
    # Conntrack template
    # ------------------------------------------------------------------

    class _ConntrackImpl:
        """Concrete Conntrack template compiled against LinuxSdwanRouter.

        Reads use ``conntrack`` CLI when available and ``/proc`` files for
        aggregate counters. The container image must include
        ``conntrack-tools`` (apt: ``conntrack``) for write operations
        (drop / flush / per-flow lookup); read-only ``get_stats`` and
        ``get_max_connections`` work from ``/proc`` alone.
        """

        def __init__(self, device: "LinuxSdwanRouter") -> None:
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

    # ------------------------------------------------------------------
    # IpInterface capability — required by SdwanRouterDevice archetype.
    # Delegates to LinuxDevice's native methods. Three methods not on
    # LinuxDevice (mtu, enable/disable_ipv6) shell out directly.
    # ------------------------------------------------------------------

    class _IpInterfaceImpl:
        """IpInterface capability over LinuxDevice's native methods."""

        def __init__(self, device: "LinuxSdwanRouter") -> None:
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
    # PcapCapture capability — required by SdwanRouterDevice archetype.
    # ------------------------------------------------------------------

    class _PcapCaptureImpl:
        """PcapCapture capability over LinuxDevice's native methods."""

        def __init__(self, device: "LinuxSdwanRouter") -> None:
            self._device = device

        def start_tcpdump(
            self,
            interface: str,
            port: str | None,
            output_file: str = "pkt_capture.pcap",
            filters: dict[str, str] | None = None,
            additional_filters: str | None = "",
        ) -> str:
            return self._device.start_tcpdump(
                interface, port, output_file, filters, additional_filters
            )

        def stop_tcpdump(self, process_id: str) -> None:
            self._device.stop_tcpdump(process_id)

        def tshark_read_pcap(
            self,
            fname: str,
            additional_args: str | None = None,
            timeout: int = 30,
            rm_pcap: bool = False,
        ) -> str:
            return self._device.tshark_read_pcap(
                fname, additional_args, timeout, rm_pcap
            )
