"""iPerf3 traffic generator device implementation.

Ported from boardfarm3.devices.iperf_traffic_generator.IperfTrafficGenerator.

Implements :class:`~testprotocols.IperfGenerator` using iPerf3 on a dedicated
``traffic-gen`` Docker container.  Each instance is both a traffic source (iPerf3
client) and a traffic sink (iPerf3 server pool).

**Dual-role container:**

The ``traffic-gen`` container boots with 10 iPerf3 server daemons (ports 5201-5210),
allowing up to 10 concurrent inbound flows.  The device driver manages outbound flows
by spawning background iPerf3 client processes on demand.

**Multi-flow support:**

Each :meth:`start_traffic` call spawns an independent iPerf3 client process with its
own result file, identified by a ``flow_id``.  Multiple flows can run concurrently
from a single device instance.
"""

from __future__ import annotations

import json
import logging
import time
from argparse import Namespace
from ipaddress import IPv4Address

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect
from testprotocols.models.traffic import TrafficResult, TrafficSpec

from . import _linux_iface as _iface
from ._connect import close_console, open_console

logger = logging.getLogger(__name__)

_SERVER_PORT_START = 5201
_SERVER_PORT_END = 5211
_SERVER_PORTS = list(range(_SERVER_PORT_START, _SERVER_PORT_END))


class IperfTrafficGenerator(VitroDevice):
    """Traffic generator using iPerf3 on a remote Linux container.

    Standalone SSH container running iPerf3 for background load generation with DSCP
    marking.  Manages a pool of iPerf3 server processes (ports 5201-5210) and tracks
    multiple concurrent outbound client flows.

    Config expects:
        simulated_ip: IP address for traffic sourcing
    """

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._simulated_ip = config.get("simulated_ip", "")
        self._active_flows: dict[str, dict] = {}
        self._flow_counter: int = 0
        self.iperf_generator = self._IperfGeneratorImpl(self)
        # IperfTrafficGeneratorDevice archetype additionally requires
        # ip_interface. Wrapped over the testbed-local _linux_iface helpers.
        self.ip_interface = self._IpInterfaceImpl(self)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Connect and verify iperf3 is available."""
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        self.execute_command("iperf3 --version", timeout=10)
        logger.info("%s booted successfully", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        """Start iPerf3 server pool on ports 5201-5210."""
        self._ensure_server_pool()
        logger.info(
            "%s configured with server pool on ports %d-%d",
            self.device_name,
            _SERVER_PORT_START,
            _SERVER_PORT_END - 1,
        )

    def close(self) -> None:
        """Stop all traffic and disconnect."""
        try:
            self.iperf_generator.stop_all_traffic()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.execute_command("pkill -f iperf3 || true")
        except Exception:  # noqa: BLE001
            pass
        close_console(self._console)
        self._console = None

    # ------------------------------------------------------------------
    # Connectivity + interface helpers (called by inner _IpInterfaceImpl)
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

    def set_interface_mtu_size(self, interface: str, mtu: int) -> None:
        _iface.set_interface_mtu(self._require_console(), interface, mtu)

    def set_static_ip(self, interface, ip_address, netmask) -> None:
        _iface.set_static_ip(self._require_console(), interface, ip_address, netmask)

    def remove_static_ip(self, interface: str) -> None:
        _iface.remove_static_ip(self._require_console(), interface)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _ensure_server_pool(self) -> None:
        """Start iPerf3 server daemons on ports 5201-5210 if not already running."""
        for port in _SERVER_PORTS:
            pid_file = f"/run/iperf3_{port}.pid"
            check = self.execute_command(
                f"test -f {pid_file} && kill -0 $(cat {pid_file}) 2>/dev/null"
                " && echo RUNNING || echo STOPPED"
            )
            if "RUNNING" not in check:
                self.execute_command(
                    f"iperf3 --server --daemon --pidfile {pid_file} --port {port}"
                )
                logger.debug(
                    "%s: started iPerf3 server on port %d",
                    self.device_name,
                    port,
                )

    def _allocate_port(self, destination: str) -> int:
        """Auto-allocate a server port not already used by active flows to *destination*.

        :param destination: Target IP address.
        :return: Available port number from the server pool range.
        :raises RuntimeError: if all ports to *destination* are in use.
        """
        used = {
            f["port"]
            for f in self._active_flows.values()
            if f["destination"] == destination
        }
        for port in _SERVER_PORTS:
            if port not in used:
                return port
        msg = (
            f"All {len(_SERVER_PORTS)} server ports to {destination} are in use on "
            f"{self.device_name!r}. Stop some flows first."
        )
        raise RuntimeError(msg)

    @staticmethod
    def _build_iperf3_cmd(
        spec: TrafficSpec,
        flow_id: str,
        port: int,
        result_file: str,
    ) -> str:
        """Build the iPerf3 client command string.

        :param spec: Traffic parameters.
        :param flow_id: Unique flow identifier (used in process title for pkill).
        :param port: Target server port.
        :param result_file: Path on the remote device for JSON output.
        :return: Shell command string.
        """
        tos = spec.dscp << 2
        parts = [
            "iperf3",
            "--client",
            spec.destination,
            "--port",
            str(port),
            "--time",
            str(spec.duration_s),
            "--bandwidth",
            f"{spec.bandwidth_mbps}M",
            "--tos",
            str(tos),
            "--json",
            "--logfile",
            result_file,
            "--forceflush",
            f"--title {flow_id}",
        ]
        if spec.protocol == "udp":
            parts.append("--udp")
        if spec.parallel_streams > 1:
            parts.extend(["--parallel", str(spec.parallel_streams)])

        cmd = " ".join(parts)
        return f"nohup sh -c '{cmd}' > /dev/null 2>&1 &"

    @staticmethod
    def _parse_iperf3_json(raw: str, dscp: int = 0) -> TrafficResult:
        """Parse iPerf3 JSON output into a :class:`TrafficResult`.

        When iPerf3 is killed mid-flow (``--forceflush`` + ``--logfile``), the
        result file may contain multiple concatenated JSON documents from
        incremental flushes.  We decode them all and use the **last** one that
        contains an ``"end"`` summary block (the final report written on
        termination).  Falls back to the last successfully parsed object if
        none contain ``"end"``.

        :param raw: Raw JSON string from iPerf3 ``--json`` output.
        :param dscp: DSCP value that was configured for this flow.
        :return: Parsed :class:`TrafficResult`.
        """
        idx = raw.find("{")
        if idx < 0:
            logger.warning("No JSON found in iPerf3 output")
            return TrafficResult(dscp_marking=dscp)

        decoder = json.JSONDecoder()
        documents: list[dict] = []
        pos = idx
        while pos < len(raw):
            next_brace = raw.find("{", pos)
            if next_brace < 0:
                break
            try:
                obj, end_idx = decoder.raw_decode(raw, next_brace)
                documents.append(obj)
                pos = end_idx
            except json.JSONDecodeError:
                pos = next_brace + 1

        if not documents:
            logger.warning("Failed to parse any JSON from iPerf3 output")
            return TrafficResult(dscp_marking=dscp)

        data = next(
            (d for d in reversed(documents) if "end" in d),
            documents[-1],
        )

        end = data.get("end", {})
        sum_sent = end.get("sum_sent", {})
        sum_received = end.get("sum_received", {})
        sum_udp = end.get("sum", {})

        sent_bps = sum_sent.get("bits_per_second", 0.0)
        recv_bps = sum_received.get(
            "bits_per_second", sum_udp.get("bits_per_second", 0.0)
        )
        loss_pct = sum_udp.get("lost_percent", sum_sent.get("lost_percent", 0.0))
        jitter_ms = sum_udp.get("jitter_ms")

        return TrafficResult(
            sent_mbps=sent_bps / 1_000_000,
            received_mbps=recv_bps / 1_000_000,
            loss_percent=loss_pct,
            jitter_ms=jitter_ms,
            dscp_marking=dscp,
        )

    # ------------------------------------------------------------------
    # IperfGenerator template implementation (inner class)
    # ------------------------------------------------------------------

    class _IperfGeneratorImpl:
        """Concrete IperfGenerator template compiled against IperfTrafficGenerator."""

        def __init__(self, device: "IperfTrafficGenerator") -> None:
            self._device = device

        @property
        def server_ip(self) -> str:
            """Return the IP address of this generator's iPerf3 server."""
            device = self._device
            return device._simulated_ip or device.config.get("ipaddr", "")

        @property
        def active_flows(self) -> list[str]:
            """Return list of currently active traffic flow IDs."""
            return list(self._device._active_flows.keys())

        def start_traffic(self, spec: TrafficSpec) -> str:
            """Start a background iPerf3 client flow.  Non-blocking.

            Spawns an iPerf3 client process in the background.  The process writes JSON
            results to a per-flow file on completion.

            :param spec: Traffic parameters.
            :return: Opaque flow identifier (e.g. ``"flow_0"``).
            """
            device = self._device
            flow_id = f"flow_{device._flow_counter}"
            device._flow_counter += 1

            port = (
                spec.port
                if spec.port is not None
                else device._allocate_port(spec.destination)
            )
            result_file = f"/tmp/iperf3_{flow_id}_result.json"

            cmd = IperfTrafficGenerator._build_iperf3_cmd(
                spec, flow_id, port, result_file
            )
            logger.info(
                "%s: starting flow %s -> %s:%d (%s Mbps, DSCP %d, %s)",
                device.device_name,
                flow_id,
                spec.destination,
                port,
                spec.bandwidth_mbps,
                spec.dscp,
                spec.protocol,
            )
            device.execute_command(cmd)

            device._active_flows[flow_id] = {
                "result_file": result_file,
                "port": port,
                "destination": spec.destination,
                "dscp": spec.dscp,
            }
            return flow_id

        def stop_traffic(self, flow_id: str) -> TrafficResult:
            """Stop a specific iPerf3 client flow and return its results.

            :param flow_id: Identifier returned by :meth:`start_traffic`.
            :return: :class:`TrafficResult` with achieved rates and loss statistics.
            :raises KeyError: if *flow_id* is not in the active flows set.
            """
            device = self._device
            if flow_id not in device._active_flows:
                msg = (
                    f"Flow {flow_id!r} not found on {device.device_name!r}. "
                    f"Active flows: {list(device._active_flows)}"
                )
                raise KeyError(msg)
            flow = device._active_flows.pop(flow_id)

            logger.info("%s: stopping flow %s", device.device_name, flow_id)
            device.execute_command(f"pkill -f 'iperf3.*{flow_id}' 2>/dev/null || true")
            time.sleep(0.5)

            return self._read_flow_result(device, flow)

        def stop_all_traffic(self) -> dict[str, TrafficResult]:
            """Stop ALL active iPerf3 client flows and return results for each.

            :return: ``{flow_id: TrafficResult}`` for every flow that was active.
            """
            device = self._device
            if not device._active_flows:
                return {}

            logger.info(
                "%s: stopping all flows (%d active)",
                device.device_name,
                len(device._active_flows),
            )
            device.execute_command(
                "pkill -f 'iperf3.*--logfile /tmp/iperf3_' 2>/dev/null || true"
            )
            time.sleep(0.5)

            results: dict[str, TrafficResult] = {}
            for fid, flow in list(device._active_flows.items()):
                results[fid] = self._read_flow_result(device, flow)
            device._active_flows.clear()
            return results

        def run_traffic(self, spec: TrafficSpec) -> TrafficResult:
            """Run a single iPerf3 flow to completion.  Blocking.

            :param spec: Traffic parameters.
            :return: :class:`TrafficResult` with achieved rates and loss statistics.
            """
            flow_id = self.start_traffic(spec)
            time.sleep(spec.duration_s + 2)
            return self.stop_traffic(flow_id)

        @staticmethod
        def _read_flow_result(
            device: IperfTrafficGenerator, flow: dict
        ) -> TrafficResult:
            """Read and parse the iPerf3 JSON result file for a completed flow.

            :param device: The owning device instance.
            :param flow: Flow metadata dict (from ``_active_flows``).
            :return: Parsed :class:`TrafficResult`, or a zero-valued result on parse failure.
            """
            result_file = flow["result_file"]
            raw = device.execute_command(
                f"cat {result_file} 2>/dev/null || echo '{{}}'"
            )
            device.execute_command(f"rm -f {result_file}")
            return IperfTrafficGenerator._parse_iperf3_json(
                raw, dscp=flow.get("dscp", 0)
            )

    # ------------------------------------------------------------------
    # IpInterface capability — required by IperfTrafficGeneratorDevice archetype.
    # ------------------------------------------------------------------

    class _IpInterfaceImpl:
        """IpInterface capability over the substrate's native methods."""

        def __init__(self, device: "IperfTrafficGenerator") -> None:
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

        def set_interface_mtu_size(self, interface: str, mtu: int) -> None:
            self._device.set_interface_mtu_size(interface, mtu)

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
