# SDWAN Digital Twin — Testbed Configuration

**Status:** Deployed — vitro-bdd port of the boardfarm-bdd SDWAN digital twin
**Related:** [`../README.md`](../README.md) · [`../../../docs/architecture/vitro-five-layer-model.md`](../../../docs/architecture/vitro-five-layer-model.md)

---

## Configuration File Reference

The SDWAN testbed uses **dedicated configuration files** so it can coexist with other example testbeds (e.g. SIP telephony) on the same host. All references in this document and related implementation plans use these paths, relative to the example root (`examples/sdwan-digital-twin/`).

| Purpose | File | Location |
| :--- | :--- | :--- |
| **Vitro inventory** | `inventory.json` | `vitro_config/inventory.json` |
| **Vitro environment** | `environment.json` | `vitro_config/environment.json` |
| **Docker Compose** | `docker-compose-sdwan.yaml` | `raikou/docker-compose-sdwan.yaml` |
| **Raikou OVS topology** | `config_sdwan.json` | `raikou/config_sdwan.json` |

**Docker project name:** `vitro-bdd-sdwan` (set via `name:` in `docker-compose-sdwan.yaml` or `-p vitro-bdd-sdwan`).

**CLI usage:**
```bash
# Bring the SDWAN testbed up
docker compose -p vitro-bdd-sdwan -f raikou/docker-compose-sdwan.yaml up -d

# Run pytest-bdd scenarios (from the example root, with the project venv activated)
pytest test_suites/pytest_fw/ \
    --board-name sdwan-digital-twin \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json
```

---

## Overview

The SDWAN testbed is a fully Dockerised, Raikou-orchestrated environment that simulates a WAN Edge Appliance deployment with two independent WAN paths and a set of north-side application services. It operates on two distinct network layers:

- **OVS Management Bridge** (`192.168.55.0/24`): SSH access from the host to most containers. The DUT (`linux-sdwan-router`) has no management interface — vitro accesses it via `docker exec` (`connection_type: local_cmd`).
- **Simulated Network** (seven OVS bridges): The functional testbed topology created by Raikou using Open vSwitch. This is the network through which test traffic actually flows.

The Raikou orchestrator container reads `raikou/config_sdwan.json`, which declares the OVS bridge topology and the interface assignments for each container. Docker Compose (`raikou/docker-compose-sdwan.yaml`) starts the containers; Raikou then wires them together via OVS.

---

## 1. Network Architecture

### 1.1 Component Overview

| Component | Vitro Role | Container Name | Description |
| :--- | :--- | :--- | :--- |
| **Linux SD-WAN Router** | DUT (`linux_sdwan_router`) | `linux-sdwan-router` | Device Under Test. FRR + Policy-Based Routing + StrongSwan + SLA probe. Dual WAN. Accessed via `docker exec`. |
| **WAN1 Traffic Controller** | Impairment (`linux_traffic_controller`) | `wan1-tc` | Pure `tc netem` impairment emulator on the MPLS/Fiber path. North-side on `north-wan1`. |
| **WAN2 Traffic Controller** | Impairment (`linux_traffic_controller`) | `wan2-tc` | Pure `tc netem` impairment emulator on the Internet/Cable path. North-side on `north-wan2`. |
| **App-Router** | Infrastructure | `app-router` | CONNMARK policy router. Connects per-WAN north-side networks to the shared app-services network. Ensures symmetric return routing — replies leave via the same WAN that ingressed. Not a vitro device. |
| **LAN Client** | Client (`playwright_qoe_client`) | `lan-qoe-client` | Playwright-based QoE measurement container (productivity HTTP/HTTPS, streaming HLS, conferencing WebRTC). |
| **Productivity Server** | Server (north-side) | `productivity-server` | Nginx Mock SaaS (HTTP :8080, HTTPS :443). Separate from `streaming-server` to enable independent L7 path steering. |
| **Streaming Server** | Server (north-side, `linux_streaming_server`) | `streaming-server` | Nginx HLS streaming edge (proxies to MinIO via the `content-internal` bridge). Vitro device — registers `ensure_content_available()` for idempotent content ingest. |
| **MinIO Content Store** | Infrastructure | `minio` | S3-compatible object store. Holds HLS manifests and `.ts` segments. Connected to `content-internal` only — invisible to test traffic. |
| **Conferencing Server** | Server (north-side) | `conf-server` | `pion`-based WebRTC echo server (WSS :8443) for conferencing QoE measurement. |
| **IPsec Hub** | Infrastructure | `ipsec-hub` | StrongSwan IKEv2 responder peer for the DUT's site-to-site VPN tunnel. |
| **LAN Traffic Generator** | Load (`iperf_traffic_generator`) | `lan-traffic-gen` | iPerf3 client/server container for QoS contention background load. |
| **North Traffic Generator** | Load (`iperf_traffic_generator`) | `north-traffic-gen` | iPerf3 client/server container on the north-segment. Receives upstream traffic and can initiate downstream. |
| **Log Collector** | Infrastructure | `log-collector` | Fluent Bit container reading container stdout/stderr via the Docker socket. Writes a unified, timestamped log to `raikou/logs/sdwan-testbed.log`. No OVS interfaces — log traffic never enters the simulated network. |
| **Raikou Orchestrator** | Infrastructure | `orchestrator` | OVS bridge manager. Creates and wires the simulated network. Runs in `network_mode: host`. No test traffic. |

### 1.2 Network Segments

| OVS Bridge | Subnet | Purpose |
| :--- | :--- | :--- |
| `mgmt` | `192.168.55.0/24` | Management network — host SSH access (host gw `192.168.55.1`) |
| `lan-segment` | `192.168.10.0/24` | LAN side — clients and DUT LAN port |
| `dut-wan1` | `10.10.1.0/30` | Point-to-point: DUT WAN1 ↔ WAN1-TC south port |
| `dut-wan2` | `10.10.2.0/30` | Point-to-point: DUT WAN2 ↔ WAN2-TC south port |
| `north-wan1` | `172.16.1.0/24` | Per-WAN north side: WAN1-TC ↔ app-router |
| `north-wan2` | `172.16.2.0/24` | Per-WAN north side: WAN2-TC ↔ app-router |
| `north-segment` | `172.16.0.0/24` | App-services network: app-router ↔ application servers and IPsec hub |
| `content-internal` | `10.100.0.0/30` | Internal only — `streaming-server` (HLS proxy) ↔ `minio` content origin |

---

## 2. Network Topology Diagrams

### 2.1 OVS Management Bridge

All containers use `network_mode: none`. Vitro accesses them via the OVS `mgmt` bridge — no Docker port mappings.

> **Device access:** The `linux-sdwan-router` (DUT) has **no** management bridge interface. All its interfaces come from Raikou OVS. Vitro accesses it via `docker exec` (`connection_type: local_cmd`). This prevents management-network traffic from influencing device forwarding decisions.

![OVS Management Bridge — SDWAN](sdwan-management-bridge.svg)

*[Edit source](sdwan-management-bridge.excalidraw)*

### 2.2 Simulated Network Topology (Dual WAN)

This is the functional testbed network created by Raikou using OVS bridges. Test traffic flows here.

![Simulated Network Topology — SDWAN](sdwan-topology.svg)

*[Edit source](sdwan-topology.excalidraw)*

---

## 3. Per-Segment Detail

### 3.1 LAN Segment (`lan-segment` bridge)

| Container | Interface | IP Address | Role |
| :--- | :--- | :--- | :--- |
| `linux-sdwan-router` | `eth-lan` | `192.168.10.1/24` | LAN gateway |
| `lan-qoe-client` | `eth1` | `192.168.10.10/24` | QoE client — Playwright measurements |
| `lan-traffic-gen` | `eth1` | `192.168.10.20/24` | TrafficGenerator — iPerf3 client/server |

### 3.2 DUT–WAN1 Segment (`dut-wan1` bridge)

Point-to-point link between the DUT WAN1 interface and the WAN1 Traffic Controller's south-facing port. Simulates the MPLS/Fiber uplink.

| Container | Interface | IP Address | Role |
| :--- | :--- | :--- | :--- |
| `linux-sdwan-router` | `eth-wan1` | `10.10.1.1/30` | DUT WAN1 interface (MPLS/Fiber) |
| `wan1-tc` | `eth-dut` | `10.10.1.2/30` | TC south port — WAN1 gateway seen by DUT |

### 3.3 DUT–WAN2 Segment (`dut-wan2` bridge)

Point-to-point link between the DUT WAN2 interface and the WAN2 Traffic Controller's south-facing port. Simulates the Internet/Cable uplink.

| Container | Interface | IP Address | Role |
| :--- | :--- | :--- | :--- |
| `linux-sdwan-router` | `eth-wan2` | `10.10.2.1/30` | DUT WAN2 interface (Internet/Cable) |
| `wan2-tc` | `eth-dut` | `10.10.2.2/30` | TC south port — WAN2 gateway seen by DUT |

### 3.4 North-WAN1 Segment (`north-wan1` bridge)

Per-WAN north-side link between WAN1 Traffic Controller and the app-router.

| Container | Interface | IP Address | Role |
| :--- | :--- | :--- | :--- |
| `wan1-tc` | `eth-north` | `172.16.1.1/24` | WAN1 north-side egress |
| `app-router` | `eth-wan1` | `172.16.1.254/24` | App-router WAN1 ingress — CONNMARK tags connections arriving from WAN1 |

### 3.5 North-WAN2 Segment (`north-wan2` bridge)

Per-WAN north-side link between WAN2 Traffic Controller and the app-router.

| Container | Interface | IP Address | Role |
| :--- | :--- | :--- | :--- |
| `wan2-tc` | `eth-north` | `172.16.2.1/24` | WAN2 north-side egress |
| `app-router` | `eth-wan2` | `172.16.2.254/24` | App-router WAN2 ingress — CONNMARK tags connections arriving from WAN2 |

### 3.6 App-Services Segment (`north-segment` bridge)

The simulated Internet/cloud services network. The app-router connects this segment to the per-WAN north bridges, providing symmetric return routing via CONNMARK + policy routing. All application services and the IPsec hub reside here with a common gateway of `172.16.0.254` (app-router).

| Container | Interface | IP Address | Role |
| :--- | :--- | :--- | :--- |
| `app-router` | `eth-south` | `172.16.0.254/24` | Default gateway for all app services — symmetric return routing |
| `productivity-server` | `eth1` | `172.16.0.10/24` | Nginx Mock SaaS (HTTP :8080, HTTPS :443) |
| `streaming-server` | `eth1` | `172.16.0.11/24` | Nginx HLS streaming edge (HTTPS :8443) — north-side ingress; proxies to MinIO via `eth2` |
| `conf-server` | `eth1` | `172.16.0.12/24` | `pion`-based WebRTC echo server (WSS :8443) |
| `ipsec-hub` | `eth1` | `172.16.0.20/24` | StrongSwan IKEv2 responder — site-to-site VPN hub |
| `north-traffic-gen` | `eth1` | `172.16.0.25/24` | TrafficGenerator — iPerf3 client/server (north side) |

### 3.7 Content-Internal Segment (`content-internal` bridge)

An isolated point-to-point link between `streaming-server` and `minio`. This bridge is invisible to all test traffic — LAN clients cannot reach MinIO directly. The streaming server proxies all HLS requests to MinIO over this bridge using the Raikou-assigned IP address (`10.100.0.2:9000`), deliberately avoiding Docker's default DNS resolution to enforce testbed isolation.

| Container | Interface | IP Address | Role |
| :--- | :--- | :--- | :--- |
| `streaming-server` | `eth2` | `10.100.0.1/30` | HLS proxy → MinIO egress |
| `minio` | `eth1` | `10.100.0.2/30` | MinIO S3 API endpoint for streaming-server proxy |

> **Management access to MinIO:** The `minio` container has a management bridge interface (`eth0` on OVS `mgmt`, `192.168.55.30`), which exposes the S3 API (:9000) and web console (:9001) directly on the management bridge. This is used exclusively for content ingest (`mc cp`) and operational debugging. It does not carry any testbed traffic.

---

## 4. Raikou Configuration

### 4.1 `config_sdwan.json` — OVS Bridge and Interface Assignments

**Location:** `raikou/config_sdwan.json`

The Raikou orchestrator reads this file at startup and:
1. Creates the eight OVS bridges (1 mgmt + 7 simulated).
2. For each container entry, creates a veth pair, attaches one end to the named OVS bridge, and injects the other end into the container with the specified name and IP assignment.

The full file is in `raikou/config_sdwan.json`. Excerpt covering the DUT and one WAN-TC:

```json
{
    "bridge": {
        "mgmt":             { "iprange": "192.168.55.0/24", "ipaddress": "192.168.55.1/24" },
        "lan-segment":      {},
        "dut-wan1":         {},
        "dut-wan2":         {},
        "north-wan1":       {},
        "north-wan2":       {},
        "north-segment":    {},
        "content-internal": {}
    },
    "container": {
        "linux-sdwan-router": [
            { "bridge": "lan-segment", "iface": "eth-lan",  "ipaddress": "192.168.10.1/24" },
            { "bridge": "dut-wan1",    "iface": "eth-wan1", "ipaddress": "10.10.1.1/30" },
            { "bridge": "dut-wan2",    "iface": "eth-wan2", "ipaddress": "10.10.2.1/30" }
        ],
        "wan1-tc": [
            { "bridge": "mgmt",       "iface": "eth0",      "ipaddress": "192.168.55.20/24" },
            { "bridge": "dut-wan1",   "iface": "eth-dut",   "ipaddress": "10.10.1.2/30" },
            { "bridge": "north-wan1", "iface": "eth-north", "ipaddress": "172.16.1.1/24" }
        ]
    }
}
```

### 4.2 `docker-compose-sdwan.yaml`

**Location:** `raikou/docker-compose-sdwan.yaml`

All test-traffic containers run with `network_mode: none` — Raikou is the sole source of network interfaces. The `log-collector` and `orchestrator` are operational containers (not in `config_sdwan.json`); the orchestrator runs in `network_mode: host` so it can drive Docker + OVS on the host.

#### Resource Allocation (selected)

The compose file enforces CPU and memory limits via `deploy.resources`. Latency-sensitive containers (DUT, traffic controllers) get reservations to protect SLA-probe timers from being starved by CPU-hungry containers (Chromium/Playwright, iPerf3 saturation).

| Container | CPU Limit | CPU Reservation | Memory Limit |
| :--- | :---: | :---: | :---: |
| `linux-sdwan-router` | 2.0 | 1.5 | 512M |
| `wan1-tc` / `wan2-tc` | 0.5 | 0.25 | 128M |
| `app-router` | 0.25 | 0.1 | 64M |
| `lan-qoe-client` | 3.0 | 1.5 | 3G |
| `productivity-server` | 1.0 | 0.5 | 256M |
| `streaming-server` | 2.0 | 1.0 | 512M |
| `conf-server` | 1.0 | 0.5 | 256M |
| `ipsec-hub` | 0.5 | 0.25 | 128M |
| `minio` | 1.0 | — | 256M |
| `lan-traffic-gen` / `north-traffic-gen` | 1.0 | 0.5 | 256M |
| `log-collector` | 0.25 | 0.1 | 128M |
| `orchestrator` | 0.5 | 0.25 | 128M |

**Minimum recommended host:** 8 physical cores (16 threads), 32 GB RAM. On smaller CI runners, reduce `lan-qoe-client` and `streaming-server` to `cpus: '1.0'`.

---

## 5. Container Specifications

### 5.1 Access Summary

All containers use `network_mode: none`. Management access is via the OVS `mgmt` bridge — no Docker port mappings.

| Container | Management IP | Services | Connection Method |
| :--- | :--- | :--- | :--- |
| `linux-sdwan-router` | — | — | `docker exec -it linux-sdwan-router bash` |
| `wan1-tc` | `192.168.55.20` | SSH | `ssh root@192.168.55.20` |
| `wan2-tc` | `192.168.55.21` | SSH | `ssh root@192.168.55.21` |
| `app-router` | `192.168.55.22` | — | `docker exec -it app-router sh` |
| `lan-qoe-client` | `192.168.55.8` | SSH, SOCKSv5 (:8080) | `ssh root@192.168.55.8` |
| `lan-traffic-gen` | `192.168.55.24` | SSH | `ssh root@192.168.55.24` |
| `north-traffic-gen` | `192.168.55.25` | SSH | `ssh root@192.168.55.25` |
| `productivity-server` | `192.168.55.26` | SSH, HTTP/HTTPS | `ssh root@192.168.55.26` |
| `streaming-server` | `192.168.55.27` | SSH, HTTP/HTTPS | `ssh root@192.168.55.27` |
| `conf-server` | `192.168.55.28` | SSH, WSS (:8443) | `ssh root@192.168.55.28` |
| `ipsec-hub` | `192.168.55.29` | — | `docker exec -it ipsec-hub bash` |
| `minio` | `192.168.55.30` | S3 API (:9000), Console (:9001) | `mc alias set testbed http://192.168.55.30:9000 testbed testbed-secret` |
| `log-collector` | — | — | `tail -f raikou/logs/sdwan-testbed.log` |

**Default credentials:** `root` / `boardfarm`

### 5.2 Component Image Sources

All testbed images are published from the [`alottabits/test-components`](https://github.com/alottabits/test-components) repository as `ghcr.io/alottabits/test-components/<name>:<tag>`. Tags are pinned in `raikou/docker-compose-sdwan.yaml`.

| Container | Image | Pinned Tag |
| :--- | :--- | :--- |
| `linux-sdwan-router` | `sdwan-router` | `0.04` |
| `wan1-tc` / `wan2-tc` | `traffic-controller` | `0.03` |
| `app-router` | `app-router` | `0.01` |
| `lan-qoe-client` | `lan-qoe-client` | `0.02` |
| `lan-traffic-gen` / `north-traffic-gen` | `traffic-gen` | `0.01` |
| `productivity-server` | `productivity-server` | `0.02` |
| `streaming-server` | `streaming-server` | `0.02` |
| `conf-server` | `conf-server` | `0.02` |
| `ipsec-hub` | `ipsec-hub` | `0.01` |
| `minio` | `minio` | `0.01` |
| `log-collector` | `fluent/fluent-bit` | `3.2` |
| `orchestrator` | `ghcr.io/ketantewari/raikou/orchestrator` | `v1` |

### 5.3 Centralized Log Access

The `log-collector` container (Fluent Bit) tails Docker JSON log files for every container in the project and writes a unified file at `raikou/logs/sdwan-testbed.log`. Format: `[ISO-8601 timestamp] [container_name] <message>`. Useful one-liners:

```bash
# Live tail across all containers
tail -f raikou/logs/sdwan-testbed.log

# Filter by container
grep linux-sdwan-router raikou/logs/sdwan-testbed.log | tail -50

# Time-window correlation (reconstruct the full event sequence)
awk '/2026-04-27T06:00:35/,/2026-04-27T06:00:50/' raikou/logs/sdwan-testbed.log
```

The Fluent Bit configuration is mounted from `raikou/components/log-collector/`. See that directory for the `fluent-bit.conf`, `parsers.conf`, and `format.lua` enrichment.

---

## 6. Vitro Integration

### 6.1 Inventory (`vitro_config/inventory.json`)

Inventory holds device identity and connection details. The DUT uses `local_cmd` (`docker exec`) for access; all other testbed-managed devices use `authenticated_ssh`. Infrastructure-only containers (`app-router`, `ipsec-hub`, `minio`, `log-collector`, `orchestrator`) are not vitro devices and do not appear here.

```json
{
    "sdwan-digital-twin": {
        "devices": [
            {
                "name": "sdwan_appliance",
                "type": "linux_sdwan_router",
                "connection_type": "local_cmd",
                "conn_cmd": ["docker exec -i linux-sdwan-router bash -i"],
                "wan_interfaces": {"wan1": "eth-wan1", "wan2": "eth-wan2"},
                "wan_gateways":   {"wan1": "10.10.1.2", "wan2": "10.10.2.2"},
                "wan_metrics":    {"wan1": 10,           "wan2": 200},
                "lan_interface":  "eth-lan"
            },
            {"name": "wan1_tc", "type": "linux_traffic_controller", "connection_type": "authenticated_ssh", "ipaddr": "192.168.55.20", "username": "root", "password": "boardfarm"},
            {"name": "wan2_tc", "type": "linux_traffic_controller", "connection_type": "authenticated_ssh", "ipaddr": "192.168.55.21", "username": "root", "password": "boardfarm"},
            {"name": "lan_qoe_client",     "type": "playwright_qoe_client",    "connection_type": "authenticated_ssh", "ipaddr": "192.168.55.8",  "username": "root", "password": "boardfarm", "simulated_ip": "192.168.10.10"},
            {"name": "lan_traffic_gen",    "type": "iperf_traffic_generator",  "connection_type": "authenticated_ssh", "ipaddr": "192.168.55.24", "username": "root", "password": "boardfarm", "simulated_ip": "192.168.10.20"},
            {"name": "north_traffic_gen",  "type": "iperf_traffic_generator",  "connection_type": "authenticated_ssh", "ipaddr": "192.168.55.25", "username": "root", "password": "boardfarm", "simulated_ip": "172.16.0.25"},
            {"name": "streaming_server",   "type": "linux_streaming_server",   "connection_type": "authenticated_ssh", "ipaddr": "192.168.55.27", "username": "root", "password": "boardfarm", "shell_prompt": "[\\w-]{2,}:[/~][\\w/~]*#", "video_id": "default"}
        ]
    }
}
```

### 6.2 Environment (`vitro_config/environment.json`)

The environment config defines per-device defaults and named impairment presets (used by step defs via `palco_operations.netem_controller.apply_preset`). Excerpt:

```json
{
    "environment_def": {
        "sdwan_appliance": {
            "sla_defaults": {
                "max_latency_ms": 150, "max_jitter_ms": 30, "max_loss_percent": 10,
                "probe_interval_ms": 100, "failover_threshold": 3, "recovery_threshold": 5
            }
        },
        "wan1_tc": {"interfaces": {
            "eth-north": {"latency_ms": 5, "jitter_ms": 1, "loss_percent": 0, "bandwidth_limit_mbps": 1000},
            "eth-dut":   {"latency_ms": 5, "jitter_ms": 1, "loss_percent": 0, "bandwidth_limit_mbps": 1000}
        }},
        "impairment_presets": {
            "pristine":      {"latency_ms": 5,   "jitter_ms": 1,  "loss_percent": 0,   "bandwidth_limit_mbps": 1000},
            "cable_typical": {"latency_ms": 15,  "jitter_ms": 5,  "loss_percent": 0.1, "bandwidth_limit_mbps": 100},
            "4g_mobile":     {"latency_ms": 80,  "jitter_ms": 30, "loss_percent": 1,   "bandwidth_limit_mbps": 20},
            "satellite":     {"latency_ms": 600, "jitter_ms": 50, "loss_percent": 2,   "bandwidth_limit_mbps": 10},
            "congested":     {"latency_ms": 25,  "jitter_ms": 40, "loss_percent": 3,   "bandwidth_limit_mbps": null}
        }
    }
}
```

### 6.3 Startup Sequence

1. **`docker compose -p vitro-bdd-sdwan -f raikou/docker-compose-sdwan.yaml up -d`** — starts all containers. The `orchestrator` starts last (`depends_on:` covers every test-traffic container).
2. **Raikou** reads `config_sdwan.json`, creates the OVS bridges, and injects veth pairs into each container with the configured IPs and interface names.
3. **Device boot** — `linux-sdwan-router` (`restart: always`) gates its init on `operstate=up` for every Raikou-injected interface (`eth-lan`, `eth-wan1`, `eth-wan2`) before starting FRR; otherwise the SLA-probe daemon fails. StrongSwan starts automatically when IKEv2 certificates are mounted.
4. **App-router init** — enables IP forwarding, creates `wan1`/`wan2` routing tables, installs CONNMARK rules for ingress WAN tagging, and adds `ip rule fwmark` entries for symmetric return.
5. **TC startup** — each Traffic Controller enables IP forwarding between `eth-dut` and `eth-north`. No impairment is applied by default (`pristine` baseline).
6. **IPsec hub** — StrongSwan starts as IKEv2 responder, awaiting tunnel initiation from the DUT.
7. **Traffic generators** — `lan-traffic-gen` and `north-traffic-gen` add static routes for remote testbed subnets via their OVS gateway, start the iPerf3 server pool (5201–5210), and launch SSHD.
8. **Content ingest** — `LinuxStreamingServer.palco_device_configure` invokes the in-image script `/root/scripts/ensure_streaming_content.sh`, which generates synthetic HLS content with FFmpeg and uploads to MinIO via `mc cp`. Idempotent — warm path returns in ~1–2 s.
9. **Vitro** parses `inventory.json` + `environment.json`, instantiates devices with merged config, runs each plugin's `palco_device_boot`/`palco_device_configure` hooks, and the testbed is ready for scenarios.

---

## 7. Network Addresses Summary

| Network | Subnet | Purpose |
| :--- | :--- | :--- |
| OVS Management Bridge | `192.168.55.0/24` | Host SSH access (DUT excluded); MinIO console/ingest |
| LAN Segment | `192.168.10.0/24` | LAN clients and DUT LAN port |
| DUT–WAN1 (p2p) | `10.10.1.0/30` | DUT WAN1 ↔ WAN1-TC south |
| DUT–WAN2 (p2p) | `10.10.2.0/30` | DUT WAN2 ↔ WAN2-TC south |
| North-WAN1 | `172.16.1.0/24` | WAN1-TC north ↔ app-router wan1 |
| North-WAN2 | `172.16.2.0/24` | WAN2-TC north ↔ app-router wan2 |
| North Segment | `172.16.0.0/24` | App-router south ↔ application services and infrastructure |
| Content-Internal (p2p) | `10.100.0.0/30` | streaming-server (HLS proxy) ↔ MinIO origin — invisible to test traffic |

### Service IP Quick Reference (simulated network)

| Service | IP | Ports | Vitro Device |
| :--- | :--- | :--- | :--- |
| DUT LAN gateway | `192.168.10.1` | — | `sdwan_appliance` |
| DUT WAN1 / WAN2 | `10.10.1.1` / `10.10.2.1` | — | `sdwan_appliance` |
| WAN1-TC south / north | `10.10.1.2` / `172.16.1.1` | — | `wan1_tc` |
| WAN2-TC south / north | `10.10.2.2` / `172.16.2.1` | — | `wan2_tc` |
| LAN traffic generator | `192.168.10.20` | 5201–5210 (iPerf3) | `lan_traffic_gen` |
| App-router wan1 / wan2 / south | `172.16.1.254` / `172.16.2.254` / `172.16.0.254` | — | — (infra) |
| Productivity server | `172.16.0.10` | 8080 (HTTP), 443 (HTTPS) | — |
| Streaming server | `172.16.0.11` | 8081 (HTTP), 8443 (HTTPS) | `streaming_server` |
| Streaming → MinIO egress | `10.100.0.1` | — (content-internal) | — |
| MinIO content origin | `10.100.0.2` | 9000 (S3 API via content-internal) | — |
| Conferencing server | `172.16.0.12` | 8443 (WSS) | — |
| IPsec hub | `172.16.0.20` | IKEv2 (500/4500 UDP) | — (infra) |
| North traffic generator | `172.16.0.25` | 5201–5210 (iPerf3) | `north_traffic_gen` |

---

## 8. Verification Commands

All commands assume the testbed is running under project name `vitro-bdd-sdwan`. Run from the example root.

```bash
# Verify all containers are running
docker compose -p vitro-bdd-sdwan -f raikou/docker-compose-sdwan.yaml ps

# Check OVS bridge topology — expect 8 bridges (mgmt + 7 simulated)
docker exec orchestrator ovs-vsctl show

# Verify DUT interface configuration
docker exec linux-sdwan-router ip addr show
docker exec linux-sdwan-router ip route show
docker exec linux-sdwan-router vtysh -c "show ip route"

# Verify app-router policy routing (CONNMARK + fwmark rules)
docker exec app-router ip rule show
docker exec app-router iptables -t mangle -L PREROUTING -n -v

# Verify LAN connectivity through DUT → app-router → app server
docker exec lan-qoe-client ping -c 3 192.168.10.1   # DUT LAN gateway
docker exec lan-qoe-client ping -c 3 172.16.0.10    # Productivity server (via active WAN)

# Verify Traffic Controller forwarding (no MASQUERADE — symmetric routing via app-router)
docker exec wan1-tc ip route show
docker exec wan1-tc tc qdisc show dev eth-north     # netem clean (pristine baseline)
docker exec wan1-tc iptables -t nat -L -n           # nat table empty

# Verify application service health (via management bridge)
curl http://192.168.55.26:8080/health                # Productivity (HTTP)
curl -k https://192.168.55.27:8443/hls/default/index.m3u8   # Streaming (HLS)

# Verify IPsec hub
docker exec ipsec-hub ipsec statusall

# SSH access spot-check across the management network
for ip in 192.168.55.20 192.168.55.21 192.168.55.8 192.168.55.24 192.168.55.25 192.168.55.26 192.168.55.27 192.168.55.28; do
    ssh -o ConnectTimeout=3 root@$ip "hostname" && echo "$ip OK"
done
```
