# SIP Telephony — Testbed Configuration

**Status:** Deployed — vitro-bdd port of UC-SIP-01/02/03
**Related:** [`../README.md`](../README.md) · [`../../../docs/architecture/vitro-five-layer-model.md`](../../../docs/architecture/vitro-five-layer-model.md)

---

## Configuration File Reference

The SIP-telephony testbed uses **dedicated configuration files** so it can coexist with other example testbeds (e.g. SDWAN) on the same host. All references in this document use these paths, relative to the example root (`examples/sip-telephony/`).

| Purpose | File | Location |
| :--- | :--- | :--- |
| **Vitro inventory** | `inventory.json` | `vitro_config/inventory.json` |
| **Vitro environment** | `environment.json` | `vitro_config/environment.json` |
| **Docker Compose** | `docker-compose-sip.yaml` | `raikou/docker-compose-sip.yaml` |
| **Raikou OVS topology** | `config_sip.json` | `raikou/config_sip.json` |
| **DNS zone** | `sip-segment.conf` | `raikou/zone/sip-segment.conf` |

**Docker project name:** `vitro-bdd-sip` (set via `name:` in `docker-compose-sip.yaml` or `-p vitro-bdd-sip`).

**CLI usage:**
```bash
# Bring the SIP testbed up
docker compose -p vitro-bdd-sip -f raikou/docker-compose-sip.yaml up -d

# Run pytest-bdd scenarios (from the example root, with the project venv activated)
pytest test_suites/pytest_fw/ \
    --board-name sip-telephony \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json
```

---

## Overview

The SIP-telephony testbed simulates a deliberately CPE/NAT-free SIP environment: a Kamailio + RTPEngine SIP proxy (`sipcenter`), an Asterisk-based voicemail sidecar, three pjsua phones, and a dnsmasq-based name service. Everything sits on a single test bridge, so SIP signalling and RTP traverse one L2 domain.

It operates on two distinct network layers:

- **OVS Management Bridge** (`192.168.55.0/24`): Host access. Most containers expose SSH on the mgmt bridge, but **vitro accesses every device via `docker exec` (`connection_type: local_cmd`)** for both the SIP proxy and the phones — there is no `authenticated_ssh` device in this example's inventory.
- **Simulated Network** (`sip-segment` 172.25.1.0/24): A single OVS bridge where SIP signalling, RTP, MWI NOTIFYs, and DNS queries all flow.

The Raikou orchestrator container reads `raikou/config_sip.json`, which declares the OVS bridge topology and the interface assignments. Docker Compose (`raikou/docker-compose-sip.yaml`) starts the containers; Raikou wires them together via OVS.

> **No CPE/NAT.** Unlike a typical home-gateway testbed, there is no CPE between the phones and the SIP proxy. Three phones speak directly to `sipcenter` over `sip-segment`. This is a deliberate scope choice — it isolates SIP / voicemail / MWI behaviour from NAT-traversal complications. Adding NAT later belongs to a separate testbed.

---

## 1. Network Architecture

### 1.1 Component Overview

| Component | Vitro Role | Container Name | Description |
| :--- | :--- | :--- | :--- |
| **SIP Proxy** | DUT (`linux_sip_server`) | `sipcenter` | Kamailio + RTPEngine. Dialog tracking, presence/MWI via `pua_rpc`, offline SIP MESSAGE via `msilo`, JSONRPC admin channel. Authoritative log: `/var/log/kamailio/kamailio.log`. Authoritative dialog count: `kamcmd dlg.stats_active`. Accessed via `docker exec`. |
| **DNS Server** | Infrastructure | `sip-dns` | dnsmasq A/AAAA records for `sipcenter.vitro.com`, `sipcenter.boardfarm.com`, `voicemail`. Every SIP consumer has `DNS_IPv4=172.25.1.2` so they resolve hostnames over the test bridge. |
| **Voicemail Sidecar** | Infrastructure | `voicemail` | Asterisk `app_voicemail`. Registers with sipcenter as `voicemail@sipcenter.vitro.com`. Publishes MWI NOTIFYs via `pua.publish` JSONRPC. |
| **Phone 1** | Endpoint (`linux_sip_phone`) | `phone1` | pjsua, extension `1000`. Accessed via `docker exec`. |
| **Phone 2** | Endpoint (`linux_sip_phone`) | `phone2` | pjsua, extension `2000`. Accessed via `docker exec`. |
| **Phone 3** | Endpoint (`linux_sip_phone`) | `phone3` | pjsua, extension `3000`. Reserved for scenarios that need a third party (e.g. busy-state setup). Accessed via `docker exec`. |
| **Log Collector** | Infrastructure | `log-collector` | Fluent Bit container reading container stdout/stderr via the Docker socket. Writes a unified, timestamped log to `raikou/logs/sip-testbed.log`. No OVS interfaces. |
| **Raikou Orchestrator** | Infrastructure | `orchestrator` | OVS bridge manager. Creates and wires the simulated network. Runs in `network_mode: host`. No test traffic. |

### 1.2 Network Segments

| OVS Bridge | Subnet | Purpose |
| :--- | :--- | :--- |
| `mgmt` | `192.168.55.0/24` | Management network — host (`192.168.55.1`) reaches container SSH/diagnostic endpoints |
| `sip-segment` | `172.25.1.0/24` (+ IPv6 `2001:dead:beef:2::/64` on sipcenter / voicemail) | Single L2 domain — SIP signalling, RTP media, DNS queries, MWI NOTIFYs |

---

## 2. Network Topology Diagrams

### 2.1 OVS Management Bridge

All containers use `network_mode: none`. Mgmt-bridge IPs are exposed for SSH and diagnostics, but the SIP devices themselves are configured in vitro's inventory with `connection_type: local_cmd` (`docker exec`). This sidesteps the need for SSH credentials inside the SIP-test fixture.

![OVS Management Bridge — SIP Telephony](sip-management-bridge.svg)

*[Edit source](sip-management-bridge.excalidraw)*

### 2.2 Simulated Network Topology

This is the functional testbed network created by Raikou using OVS. SIP signalling, RTP media, MWI NOTIFYs, and DNS queries all flow on the single `sip-segment` bridge.

![Simulated Network Topology — SIP Telephony](sip-topology.svg)

*[Edit source](sip-topology.excalidraw)*

---

## 3. Per-Segment Detail

### 3.1 SIP Segment (`sip-segment` bridge)

| Container | Interface | IPv4 | IPv6 | Role |
| :--- | :--- | :--- | :--- | :--- |
| `sip-dns` | `eth-sip` | `172.25.1.2/24` | — | dnsmasq A/AAAA — gateway `172.25.1.5` |
| `sipcenter` | `eth-sip` | `172.25.1.5/24` | `2001:dead:beef:2::5/64` | Kamailio listen address; default gw for the segment |
| `voicemail` | `eth-sip` | `172.25.1.6/24` | `2001:dead:beef:2::6/64` | Asterisk app_voicemail — gw `172.25.1.5` |
| `phone1` | `eth-sip` | `172.25.1.10/24` | — | pjsua ext `1000` — gw `172.25.1.5` |
| `phone2` | `eth-sip` | `172.25.1.11/24` | — | pjsua ext `2000` — gw `172.25.1.5` |
| `phone3` | `eth-sip` | `172.25.1.12/24` | — | pjsua ext `3000` — gw `172.25.1.5` |

> **DNS resolution.** Every SIP consumer (`sipcenter`, `voicemail`, `phone{1,2,3}`) has `DNS_IPv4=172.25.1.2` set in the compose env. Images that support DNS (`sip:v1.3.0`, `voicemail:v1.0.2+`, `phone:v1.2.0`) write `nameserver 172.25.1.2` into `/etc/resolv.conf` at startup, so hostnames like `sipcenter.vitro.com` resolve over the test bridge rather than via the Docker default.

---

## 4. Raikou Configuration

### 4.1 `config_sip.json` — OVS Bridge and Interface Assignments

**Location:** `raikou/config_sip.json`

The Raikou orchestrator reads this file at startup and:
1. Creates two OVS bridges (`mgmt` + `sip-segment`).
2. For each container entry, creates a veth pair, attaches one end to the named OVS bridge, and injects the other end into the container with the specified name and IP assignment.

```json
{
    "bridge": {
        "mgmt":        { "iprange": "192.168.55.0/24", "ipaddress": "192.168.55.1/24" },
        "sip-segment": {}
    },
    "container": {
        "sip-dns": [
            { "bridge": "mgmt",        "iface": "eth0",    "ipaddress": "192.168.55.2/24" },
            { "bridge": "sip-segment", "iface": "eth-sip", "ipaddress": "172.25.1.2/24",  "gateway": "172.25.1.5" }
        ],
        "sipcenter": [
            { "bridge": "mgmt",        "iface": "eth0",    "ipaddress": "192.168.55.5/24" },
            { "bridge": "sip-segment", "iface": "eth-sip", "ipaddress": "172.25.1.5/24",
              "ip6address": "2001:dead:beef:2::5/64" }
        ],
        "voicemail": [
            { "bridge": "mgmt",        "iface": "eth0",    "ipaddress": "192.168.55.6/24" },
            { "bridge": "sip-segment", "iface": "eth-sip", "ipaddress": "172.25.1.6/24",
              "ip6address": "2001:dead:beef:2::6/64", "gateway": "172.25.1.5" }
        ],
        "phone1": [
            { "bridge": "mgmt",        "iface": "eth0",    "ipaddress": "192.168.55.10/24" },
            { "bridge": "sip-segment", "iface": "eth-sip", "ipaddress": "172.25.1.10/24", "gateway": "172.25.1.5" }
        ],
        "phone2": [
            { "bridge": "mgmt",        "iface": "eth0",    "ipaddress": "192.168.55.11/24" },
            { "bridge": "sip-segment", "iface": "eth-sip", "ipaddress": "172.25.1.11/24", "gateway": "172.25.1.5" }
        ],
        "phone3": [
            { "bridge": "mgmt",        "iface": "eth0",    "ipaddress": "192.168.55.12/24" },
            { "bridge": "sip-segment", "iface": "eth-sip", "ipaddress": "172.25.1.12/24", "gateway": "172.25.1.5" }
        ]
    }
}
```

### 4.2 `docker-compose-sip.yaml`

**Location:** `raikou/docker-compose-sip.yaml`

All test-traffic containers run with `network_mode: none` — Raikou is the sole source of network interfaces. The `log-collector` and `orchestrator` are operational containers (not in `config_sip.json`); the orchestrator runs in `network_mode: host` so it can drive Docker + OVS on the host.

#### Resource Allocation

| Container | CPU Limit | Memory Limit |
| :--- | :---: | :---: |
| `sip-dns` | 0.25 | 64M |
| `sipcenter` | 1.0 | 512M |
| `voicemail` | 0.5 | 256M |
| `phone1` / `phone2` / `phone3` | 0.5 each | 256M each |
| `log-collector` | 0.25 | 128M |
| `orchestrator` | 0.5 | 128M |

**Minimum recommended host:** 2 physical cores, 4 GB RAM. The testbed is intentionally lightweight — no QoE measurement or traffic generation containers.

---

## 5. Container Specifications

### 5.1 Access Summary

All containers use `network_mode: none`. Mgmt access is via the OVS `mgmt` bridge. Note that **vitro itself accesses every SIP device via `docker exec`** — the mgmt-bridge IPs below are for diagnostics, not for the test runner.

| Container | Mgmt IP | Services on mgmt | Vitro access |
| :--- | :--- | :--- | :--- |
| `sip-dns` | `192.168.55.2` | — | `docker exec -it sip-dns sh` |
| `sipcenter` | `192.168.55.5` | — (test traffic only on sip-segment) | `docker exec -it sipcenter bash` (vitro) |
| `voicemail` | `192.168.55.6` | — | `docker exec -it voicemail bash` |
| `phone1` | `192.168.55.10` | — | `docker exec -it phone1 bash` (vitro) |
| `phone2` | `192.168.55.11` | — | `docker exec -it phone2 bash` (vitro) |
| `phone3` | `192.168.55.12` | — | `docker exec -it phone3 bash` (vitro) |
| `log-collector` | — | — | `tail -f raikou/logs/sip-testbed.log` |

### 5.2 Component Image Sources

All testbed images are published from the [`alottabits/test-components`](https://github.com/alottabits/test-components) repository as `ghcr.io/alottabits/test-components/<name>:<tag>`. Tags are pinned in `raikou/docker-compose-sip.yaml`.

| Container | Image | Pinned Tag |
| :--- | :--- | :--- |
| `sip-dns` | `sip-dns` | `v1.0.0` |
| `sipcenter` | `sip` | `v1.3.0` |
| `voicemail` | `voicemail` | `v1.0.2` |
| `phone1` / `phone2` / `phone3` | `phone` | `v1.2.0` |
| `log-collector` | `fluent/fluent-bit` | `3.2` |
| `orchestrator` | `ghcr.io/ketantewari/raikou/orchestrator` | `v1` |

### 5.3 Centralized Log Access

The `log-collector` container (Fluent Bit) tails Docker JSON log files for every container in the project and writes a unified file at `raikou/logs/sip-testbed.log`. Format: `[ISO-8601 timestamp] [container_name] <message>`. Useful one-liners:

```bash
# Live tail across all containers — invaluable when a scenario fails and you
# need the interleaved Kamailio + voicemail + phones view
tail -f raikou/logs/sip-testbed.log

# Filter by container
grep sipcenter raikou/logs/sip-testbed.log | tail -50
grep phone1    raikou/logs/sip-testbed.log | tail -50

# Time-window correlation across all containers
awk '/2026-04-27T09:30:15/,/2026-04-27T09:30:30/' raikou/logs/sip-testbed.log
```

The Fluent Bit configuration is mounted from `raikou/components/log-collector/`.

---

## 6. Vitro Integration

### 6.1 Inventory (`vitro_config/inventory.json`)

Inventory holds device identity and connection details. Every device uses `local_cmd` (`docker exec`); there is no `authenticated_ssh` here. Phone numbers are part of the device config (consumed by the `linux_sip_phone` driver to register with `sipcenter`).

```json
{
    "sip-telephony": {
        "devices": [
            {
                "name": "sipcenter",
                "type": "linux_sip_server",
                "connection_type": "local_cmd",
                "conn_cmd": ["docker exec -i sipcenter bash -i"],
                "ipv4_addr": "172.25.1.5",
                "ipv6_addr": "2001:dead:beef:2::5"
            },
            {
                "name": "phone1",
                "type": "linux_sip_phone",
                "connection_type": "local_cmd",
                "conn_cmd": ["docker exec -i phone1 bash -i"],
                "number": "1000",
                "sipserver_registrar_host": "sipcenter"
            },
            {
                "name": "phone2",
                "type": "linux_sip_phone",
                "connection_type": "local_cmd",
                "conn_cmd": ["docker exec -i phone2 bash -i"],
                "number": "2000",
                "sipserver_registrar_host": "sipcenter"
            },
            {
                "name": "phone3",
                "type": "linux_sip_phone",
                "connection_type": "local_cmd",
                "conn_cmd": ["docker exec -i phone3 bash -i"],
                "number": "3000",
                "sipserver_registrar_host": "sipcenter"
            }
        ]
    }
}
```

`voicemail` and `sip-dns` are infrastructure containers — they do not appear in the vitro inventory. The voicemail sidecar's reachability is asserted via `docker inspect` and `pjsip show registrations` inside one of the voicemail step defs, not via a vitro device.

### 6.2 Environment (`vitro_config/environment.json`)

Per-device defaults plus the SLA budget for call-flow steps. The phone `number` keys here are convention-only; the driver reads them from `inventory.json`.

```json
{
    "environment_def": {
        "sipcenter": {
            "sip": {
                "domain": "sipcenter.boardfarm.com",
                "transport": "udp",
                "default_codec": "PCMU",
                "expires_seconds": 60
            },
            "sla_defaults": {
                "max_setup_time_ms":     2000,
                "max_ringing_delay_ms":  1500,
                "max_media_establish_ms": 3000,
                "max_teardown_ms":       1000
            }
        },
        "phone1": { "number": "1000" },
        "phone2": { "number": "2000" },
        "phone3": { "number": "3000" }
    }
}
```

### 6.3 Startup Sequence

1. **`docker compose -p vitro-bdd-sip -f raikou/docker-compose-sip.yaml up -d`** — starts all containers. The `orchestrator` waits on every test-traffic container via `depends_on`. Voicemail and phones depend on `sip-dns` so DNS is up first.
2. **Raikou** reads `config_sip.json`, creates the `mgmt` + `sip-segment` OVS bridges, and injects veth pairs into each container with the configured IPs.
3. **`sip-dns`** starts dnsmasq using the zone file mounted from `raikou/zone/sip-segment.conf`. It serves A/AAAA records for `sipcenter.vitro.com`, `sipcenter.boardfarm.com`, and `voicemail`.
4. **`sipcenter`** starts Kamailio (with dialog, pua_rpc, msilo modules) and RTPEngine. It listens on `172.25.1.5` for SIP and on the JSONRPC Unix socket for admin operations. The container's own resolver is pointed at `172.25.1.2` so that `voicemail@sipcenter.vitro.com` registrations resolve correctly.
5. **`voicemail`** starts Asterisk's `app_voicemail` and registers as `voicemail@sipcenter.vitro.com` against `sipcenter` over the test bridge.
6. **`phone1`/`phone2`/`phone3`** start with pjsua but do not register at boot — vitro's UC-SIP background steps drive registration per scenario.
7. **Vitro** parses `inventory.json` + `environment.json`, instantiates the SIP devices, and runs each plugin's `vitro_device_boot`/`vitro_device_configure` hooks. Per-scenario `validate_use_case_phone_requirements` (UC-SIP-01) or `at_least_two_phones_registered` (UC-SIP-02/03) configures and registers exactly the phones the feature file requires, then tears them down (`phone_kill`) afterwards.

---

## 7. Network Addresses Summary

| Network | Subnet | Purpose |
| :--- | :--- | :--- |
| OVS Management Bridge | `192.168.55.0/24` | Host SSH / diagnostics |
| SIP Segment (test) | `172.25.1.0/24` | SIP signalling, RTP media, DNS, MWI |
| SIP Segment (IPv6) | `2001:dead:beef:2::/64` | IPv6 listen addresses on sipcenter / voicemail |

### Service IP Quick Reference (simulated network)

| Service | IP (simulated) | Ports | Vitro device |
| :--- | :--- | :--- | :--- |
| sipcenter (Kamailio + RTPEngine) | `172.25.1.5` | 5060/UDP (SIP), JSONRPC unix-socket | `sipcenter` |
| sip-dns (dnsmasq) | `172.25.1.2` | 53/UDP (DNS) | — (infra) |
| voicemail (Asterisk) | `172.25.1.6` | 5060/UDP (SIP via sipcenter) | — (infra) |
| phone1 (pjsua, ext 1000) | `172.25.1.10` | UA endpoint | `phone1` |
| phone2 (pjsua, ext 2000) | `172.25.1.11` | UA endpoint | `phone2` |
| phone3 (pjsua, ext 3000) | `172.25.1.12` | UA endpoint | `phone3` |

---

## 8. Verification Commands

All commands assume the testbed is running under project name `vitro-bdd-sip`. Run from the example root.

```bash
# Verify all containers are running
docker compose -p vitro-bdd-sip -f raikou/docker-compose-sip.yaml ps

# Check OVS bridge topology — expect 2 bridges (mgmt + sip-segment)
docker exec orchestrator ovs-vsctl show

# Verify the SIP segment is wired correctly
docker exec sipcenter ip addr show eth-sip
docker exec phone1    ip addr show eth-sip
docker exec phone1    ping -c 3 172.25.1.5             # sipcenter

# Verify DNS resolution over the test bridge
docker exec sipcenter getent hosts sipcenter.vitro.com
docker exec phone1    getent hosts sipcenter.boardfarm.com

# Verify Kamailio is up
docker exec sipcenter kamcmd core.uptime
docker exec sipcenter kamcmd dlg.stats_active           # active SIP dialogs

# Verify voicemail Asterisk
docker exec voicemail asterisk -rx 'core show uptime'
docker exec voicemail asterisk -rx 'pjsip show registrations'  # must include 'Registered'

# Inspect the authoritative Kamailio log
docker exec sipcenter tail -50 /var/log/kamailio/kamailio.log

# Spot-check phone-to-phone reachability over the test bridge
for n in phone1 phone2 phone3; do
    docker exec $n ping -c 2 172.25.1.5 && echo "$n → sipcenter OK"
done
```
