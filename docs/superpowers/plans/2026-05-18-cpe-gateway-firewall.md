# CPE Gateway Firewall Example — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a working `examples/cpe-gateway/` testbed that demonstrates how to integrate a *physical* CPE into vitro-bdd. The testbed mirrors a realistic in-field deployment — including a GenieACS + Mongo sidecar that provisions the CPE at boot via TR-069 — but the test code itself drives the CPE only over its serial console (UCI/`fw4`). Runs four firewall UCs (default deny, port-forward add/remove, egress block, reboot persistence). Reference example for the physical-CPE pattern, not a comprehensive CPE conformance suite.

**Architecture:** Five-layer vitro-bdd architecture. L4 capability + device-archetype Protocols come from `testprotocols`; per-testbed device drivers are written as `VitroDevice` subclasses with capability namespaces (mirroring `examples/sip-telephony` and `examples/sdwan-digital-twin`). Connection glue (`_connect.py`) and Linux-iface helpers (`_linux_iface.py`) live inside the plugin's `devices/` directory. UCs drive the CPE only over its serial console + UCI. A `GenieacsAcs` driver is also registered so live demos can hit the CPE via Python from the ACS side (TR-069 NBI); the UCs themselves don't depend on it. Mongo stays ambient (storage for the ACS), not a vitro device.

**Tech Stack:** Python 3.12 in `.venv-3.12` (created with `uv venv --python 3.12 --seed`); `vitro` from PyPI; `testprotocols` from local editable install; `pytest-vitro` from the `vitro` branch of the local `pytest-palco` repo; pytest + pytest-bdd; RPi running prplOS (USB serial console + USB-Ethernet); FRR router, BusyBox-based WAN/LAN/DHCP containers; GenieACS + Mongo (deployment realism only, not a test target); Raikou OVS orchestrator + docker compose.

---

## 📌 Scope addendum (2026-05-18) — Console-only, ACS for realism

Two scope decisions drive this addendum:

1. **The Phase 0 TR-181 capability probe** (see `examples/cpe-gateway/docs/prplos-tr069-capability-probe.md`) established that the prplOS 4.0.3 image on the testbed RPi does **not** expose `Device.Firewall.*`, `Device.NAT.PortMapping.*`, `Device.IP.*`, `Device.WiFi.*`, or any `Device.X_PRPL_*` vendor extensions. iCWMPD is installed and informing, but the `tr181-firewall` / `tr181-nat` / `tr181-ip-*` ambiorix data-model packages are absent from the build.
2. **The example is intentionally narrow** — its purpose is to show *how to integrate a physical CPE into vitro-bdd*. All test scenarios drive the CPE via its serial console only; no test code talks to the ACS. The ACS + Mongo containers stay in the Raikou topology because a realistic in-field deployment provisions the CPE via TR-069 at boot — the testbed mirrors that — but they're "ambient infrastructure", not vitro devices.

**Net effect on this plan — console-only scope:**

| Plan area | Status |
|---|---|
| Phase 2 — `GenieacsAcs` driver + per-RPC impls (Tasks 9–14) | **Re-included** (full `Tr069Server` Protocol surface only, no GUI automation). The ACS becomes a vitro device so live demos can drive the CPE via Python from the ACS side. Port the NBI REST + RPC logic from `boardfarm/boardfarm3/devices/genie_acs.py` (`GenieAcsNBI` class, lines 44–498) — do not import boardfarm types; adapt to testprotocols' `Tr069Server` Protocol and vitro's `VitroDevice` substrate. The `GenieAcsGUI` Playwright code (lines 498–1599) is out of scope. |
| Phase 4 — `Tr069Firewall` impl (Tasks 21–23) | **Deferred.** No TR-069 transport for firewall rules in this scope; the data-model packages aren't installed anyway. |
| Phase 5 (CPE driver, Task 15) — routes mechanism | **Drop.** Single transport, no `routes` class attribute, no `_UciImpls` / `_Tr069Impls` namespaces. `cpe.firewall` is the `UciFirewall` directly. The `pick_route(cpe, channel)` step helper (Task 32) becomes a constant single-channel resolver (or is removed). |
| Phase 6 — `reboot_via_tr069_and_observe_recovery` (Task 26) | **Deferred.** UC-05's reboot is triggered via the serial console (`cpe.execute_command("reboot")`) and the recovery probe is "console responsive again after N seconds". |
| Phase 7 — UC-CPE-FW-02 / UC-CPE-FW-03 | Keep, **drop the `tr069` row** from each Scenario Outline's `Examples:` table. Becomes a single-channel scenario. |
| Phase 7 — UC-CPE-FW-04 (cross-channel parity) | **Deferred.** No second channel to compare against. |
| Phase 7 — UC-CPE-FW-05 (reboot persistence) | Keep. Rewrite from "the operator reboots the CPE via tr069" → "the operator reboots the CPE via the console". |
| Phase 8 — `parity_steps.py` (Task 36) | **Deferred.** Not needed without UC-04. |
| Phase 8 — `reboot_steps.py` (Task 37) | Rewrite: trigger `cpe.execute_command("reboot")`, then poll for the prplOS login prompt to come back on the console. Replaces the `reboot_via_tr069_and_observe_recovery` import. |
| Phase 1 — inventory.json (Task 6) | Include the `acs` device entry (SSH on mgmt 192.168.55.11, NBI URL http://172.25.1.40:7557, root/bigfoot1). Needed so Phase 2's `GenieacsAcs` driver can be looked up via `device_manager.get_device_by_type(AcsDevice)`. |
| Phase 1 — raikou compose (Task 7) | **Keep ACS + Mongo + the rtr-wan attachment for ACS.** They're part of the realistic testbed. |
| Phase 9/10 expected scenario counts | 7 → **4** (UC-01 ×1 + UC-02-uci ×1 + UC-03-uci ×1 + UC-05 ×1). README in Task 41 must note the scope and link to the probe report. |

The TR-069 firewall *route* (Phase 4) is still a follow-up — add `tr181-firewall` (and friends) to the prplOS build, re-run Task 3's probe, then re-enable Phase 4, UC-04, and Task 26 in a separate plan revision.

### Reference implementations to port from

`boardfarm/boardfarm3/devices/` has working drivers for both the GenieACS NBI and the prplOS-on-RPi CPE. Port the *logic* (REST shapes, UCI command sequences, timing constants, retry strategies) — do **not** import boardfarm types. The class hierarchies don't translate: boardfarm's `LinuxDevice` becomes our `VitroDevice`, boardfarm's `ACS` / `CPE` templates become testprotocols' `AcsDevice` / `CpeDevice` Protocols, boardfarm's `ACSNBI` template becomes the per-method signatures in `testprotocols.tr069_server.Tr069Server`. Signatures are close but not identical — re-read `testprotocols/.../tr069_server.py` for the canonical shapes before porting each RPC.

| Phase | Boardfarm reference | Notes |
|---|---|---|
| Phase 2 (`GenieacsAcs.tr069_server`) | `boardfarm3/devices/genie_acs.py` — class `GenieAcsNBI` (lines 44–498) | Port REST + RPC logic verbatim, adapt signatures. |
| Phase 3 (`RpiPrplosCpe` boot hook + uci helpers) | `boardfarm3/devices/rpiprplos_cpe.py` — classes `RPiPrplOSHW` (44–311), `RPiPrplOSSW` (312–1124) | Crib `_is_tr181_ready`, `wait_for_acs_connection`, console-connect timing, UCI command sequences for firewall rules. |

---

## File Structure

All paths relative to the `vitro-bdd` repo root unless prefixed with `testprotocols/`.

**Created in `examples/cpe-gateway/`:**

```
examples/cpe-gateway/
├── README.md                                  # Task 41
├── vitro_config/
│   ├── environment.json                       # Task 6
│   └── inventory.json                         # Task 6
├── vitro_plugins/cpe/
│   ├── pyproject.toml                         # Task 5
│   └── cpe_plugin/
│       ├── __init__.py                        # Task 5 — @hookimpl vitro_add_devices
│       └── devices/
│           ├── __init__.py                    # Task 5
│           ├── _connect.py                    # Task 5 — open_console glue
│           ├── _linux_iface.py                # Task 5 — Linux iface helpers
│           ├── _routes.py                     # Task 15 — UciRoute + Tr069Route Protocols
│           ├── rpi_prplos_cpe.py              # Tasks 15–20
│           ├── genieacs_acs.py                # Task 9
│           ├── (supporting drivers — Tasks 24/25)
│           └── impls/
│               ├── __init__.py
│               ├── uci.py                     # Tasks 16–19
│               ├── tr069.py                   # Tasks 21–23
│               └── genieacs.py                # Tasks 10–13
├── raikou/
│   ├── docker-compose-cpe.yaml                # Task 7
│   ├── config_cpe.json                        # Task 7
│   └── components/log-collector/              # Optional sidecar (copy from sip-telephony)
├── docs/
│   ├── image-versions.md                      # Task 2
│   ├── prplos-tr069-capability-probe.md       # Task 3
│   └── tr181-path-mapping.md                  # Task 4
└── test_suites/
    ├── system_use_cases/                      # Tasks 27–31 (L0)
    │   └── UC-CPE-FW-{01..05}.md
    └── pytest_fw/
        ├── conftest.py                        # Task 8
        ├── pytest.ini                         # Task 8
        ├── test_cpe_gateway.py                # Task 8 — scenario loader
        ├── features/                          # Tasks 27–31 (L1)
        │   └── UC-CPE-FW-{01..05}.feature
        ├── step_defs/                         # Tasks 32–37 (L2)
        │   ├── __init__.py
        │   ├── _helpers.py                    # Task 32
        │   ├── firewall_steps.py              # Tasks 33–35
        │   ├── parity_steps.py                # Task 36
        │   └── reboot_steps.py                # Task 37
        └── unit/
            ├── __init__.py
            ├── test_genieacs_acs.py           # Tasks 9–13
            ├── test_rpi_prplos_cpe.py         # Tasks 15, 20
            ├── test_uci_impls.py              # Tasks 16–19
            ├── test_tr069_impls.py            # Tasks 21–23
            └── test_step_helpers.py           # Task 32
```

**Created in `testprotocols/` repo (separate working tree at `/home/rjvisser/projects/req-tst/testprotocols`):**

```
testprotocols/packages/testoperations/
├── src/testoperations/tr069_server.py         # Task 26 — extend with reboot_via_tr069_and_observe_recovery
└── tests/test_tr069_server.py                 # Task 26
```

---

## Working-directory conventions

- **Per-example venv.** Every `pytest`, `uv`, and `pip` command in this plan runs from inside `examples/cpe-gateway/` with `.venv-3.12` activated. Never use the host Python.
- **Two repos, two working trees.** Almost every task lives in `vitro-bdd`. Task 26 lives in `testprotocols`. The plan calls out the repo at the start of every task where it matters.

Common command prefix (assumed in every `pytest`/`uv` step unless stated otherwise):

```bash
cd examples/cpe-gateway
source .venv-3.12/bin/activate
```

---

# Phase 0 — Prerequisites and capability probe

This phase resolves the pre-plan checklist. Nothing downstream can be coded with confidence until the TR-181 surface on the actual prplOS image is known.

## Task 1: Verify hardware + image inventory

**Files:**
- Modify: `examples/cpe-gateway/docs/image-versions.md` (created in Task 2)

- [ ] **Step 1: Confirm the RPi hardware is reachable.**

The CPE under test is an RPi running prplOS, attached to the host with two USB-Ethernet dongles (LAN + WAN) bridged through Raikou OVS, plus a USB serial console at `/dev/ttyUSB0`. Confirm:

```bash
ls -l /dev/ttyUSB0
lsusb | grep -i ethernet
ip -br link
```

Expected: `/dev/ttyUSB0` exists with read/write permission for the active user (likely via group `dialout`); two USB Ethernet interfaces appear in `ip -br link` (names depend on udev — note them down).

- [ ] **Step 2: Confirm the RPi boots into prplOS.**

Open the serial console:

```bash
sudo screen /dev/ttyUSB0 115200
```

Power-cycle the RPi. Expect prplOS boot banner; root login prompt available. Note the prplOS version string from `/etc/banner` or `/etc/os-release`. Then close the screen session (`Ctrl-A k y`).

- [ ] **Step 3: Capture findings.**

No code commit yet — Task 2 creates the `image-versions.md` file where this lands. For now, jot:
- USB-Ethernet interface names
- Serial port + bitrate (`/dev/ttyUSB0` @ 115200)
- prplOS version string

## Task 2: Pin container image tags

**Files:**
- Create: `examples/cpe-gateway/docs/image-versions.md`

- [ ] **Step 1: Confirm registry tags.**

Pull each at the pinned tag and record the digest:

```bash
docker pull ghcr.io/alottabits/test-components/router:v1.2.0
docker pull ghcr.io/alottabits/test-components/wan:v1.2.0
docker pull ghcr.io/alottabits/test-components/lan:v1.2.0
docker pull ghcr.io/alottabits/test-components/dhcp:v1.2.0
docker pull ghcr.io/alottabits/test-components/acs:v1.2.0
docker pull mongo:4.4
docker pull ghcr.io/ketantewari/raikou/orchestrator:v1
```

For each, capture `docker inspect <image> --format '{{index .RepoDigests 0}}'`.

- [ ] **Step 2: Write the pinned-versions document.**

```markdown
# Container image versions — cpe-gateway

Pinned for the firewall example. Bump intentionally; never as a side-effect.

| Component | Image | Tag | Digest |
| --- | --- | --- | --- |
| Router (FRR + NAT) | `ghcr.io/alottabits/test-components/router` | v1.2.0 | sha256:... |
| WAN host | `ghcr.io/alottabits/test-components/wan` | v1.2.0 | sha256:... |
| LAN host | `ghcr.io/alottabits/test-components/lan` | v1.2.0 | sha256:... |
| DHCP | `ghcr.io/alottabits/test-components/dhcp` | v1.2.0 | sha256:... |
| GenieACS | `ghcr.io/alottabits/test-components/acs` | v1.2.0 | sha256:... |
| Mongo (ACS state) | `mongo` | 4.4 | sha256:... |
| Raikou orchestrator | `ghcr.io/ketantewari/raikou/orchestrator` | v1 | sha256:... |

## RPi CPE (under test, not containerised)

- Hardware: Raspberry Pi 4 (8GB) — see hardware lab inventory.
- Image: prplOS <version captured in Task 1>.
- Serial console: /dev/ttyUSB0 @ 115200.
- USB-Ethernet adapters: <lan-iface-name>, <wan-iface-name>.
```

- [ ] **Step 3: Commit.**

```bash
git add examples/cpe-gateway/docs/image-versions.md
git commit -m "docs(cpe-gateway): pin container image tags + record CPE hardware"
```

## Task 3: TR-181 capability probe on prplOS

**Files:**
- Create: `examples/cpe-gateway/docs/prplos-tr069-capability-probe.md`

Goal: enumerate which TR-181 objects the prplOS image actually exposes under `Device.Firewall.*`, `Device.NAT.PortMapping.*`, and any vendor extensions (`Device.X_*`). Findings drive Task 4's path-mapping decisions and gate Phase 4 (`Tr069Firewall`) impl.

- [ ] **Step 1: Bring up a minimal probe testbed (CPE + ACS only).**

Trim down the structure from `examples/sip-telephony/raikou/docker-compose-sip.yaml` to include only `acs`, `mongo`, the Raikou orchestrator, and the bridges the CPE needs to reach the ACS. Save as a *scratch* file (do not commit yet — Task 7 creates the production compose).

- [ ] **Step 2: Confirm the CPE is `Inform`-ing the ACS.**

Provision the CPE's TR-069 client to point at the GenieACS Inform URL. From the GenieACS NBI, confirm the CPE appears with a recent `_lastInform` timestamp:

```bash
curl -s "http://<acs-ip>:7557/devices?query=$(jq -cn --arg id 00256D-RPi4-CPE0001 '{_id:$id}' | jq -sRr @uri)" | jq .
```

Expected: one document, with `_lastInform` set within the last minute.

- [ ] **Step 3: GPN-walk the firewall subtree.**

Use the NBI to issue `getParameterNames` on each candidate root:

```bash
for path in 'Device.Firewall.' 'Device.NAT.PortMapping.' 'Device.X_PRPL_Firewall.'; do
  echo "=== $path ==="
  curl -s -X POST http://<acs-ip>:7557/devices/<CPE-ID>/tasks \
    -H 'Content-Type: application/json' \
    -d "{\"name\":\"getParameterNames\",\"parameterPath\":\"$path\",\"nextLevel\":false}"
  sleep 10  # let the task drain
done
```

Read back via:

```bash
curl -s "http://<acs-ip>:7557/devices/<CPE-ID>" | jq '._parameters | keys[] | select(startswith("Device.Firewall") or startswith("Device.NAT.PortMapping"))'
```

- [ ] **Step 4: For each existing object, GPN one level deeper to find writable children.**

This identifies the Source/Destination/Action fields actually present (TR-181 spec names vs vendor-extended names).

- [ ] **Step 5: Write the probe report.**

```markdown
# prplOS TR-181 capability probe — 2026-MM-DD

CPE image: prplOS <version from Task 1>.
ACS: GenieACS <version>.

## Roots that exist

- [x] / [ ] `Device.Firewall.`
- [x] / [ ] `Device.Firewall.Chain.{i}.`
- [x] / [ ] `Device.Firewall.Chain.{i}.Rule.{i}.`
- [x] / [ ] `Device.NAT.PortMapping.{i}.`
- [x] / [ ] `Device.X_PRPL_*` vendor extensions (list any found)

## Field-level findings for each existing root

(GPN nextLevel=true output transcribed here. Note types/access where useful.)

## Implications for Tr069Firewall

- Packet-filter rule administration: maps to `<resolved path>`.
- Port forwarding: maps to `<Device.NAT.PortMapping or Device.Firewall.Chain with Target=Forward>`.
- Zone administration (firewall_zones): present? `<yes/no>` — drives whether `_Tr069Impls.firewall_zones` exists.
- Counters (`get_rule_counters`): backed by TR-181? `<yes/no>` — if no, the `tr069` route omits this method.
```

- [ ] **Step 6: Commit.**

```bash
git add examples/cpe-gateway/docs/prplos-tr069-capability-probe.md
git commit -m "docs(cpe-gateway): TR-181 capability probe results for prplOS"
```

## Task 4: Translate probe findings into a path mapping

**Files:**
- Create: `examples/cpe-gateway/docs/tr181-path-mapping.md`

- [ ] **Step 1: Write the canonical mapping table.**

This is the single source of truth for Phase 4's TR-069 impl. Every `Tr069Firewall` method either has a row here or is intentionally absent from the `tr069` route.

```markdown
# Tr069Firewall → TR-181 path mapping

Derived from `prplos-tr069-capability-probe.md`. Update both documents together if the probe is re-run.

## Capability inclusion

| Method | TR-181 path | Status |
| --- | --- | --- |
| `add_rule(chain, FirewallRule)` | `AddObject Device.Firewall.Chain.{i}.Rule.` then `SPV` Source/Destination/Action/etc. | Present |
| `list_rules(chain)` | `GPN Device.Firewall.Chain.{c}.Rule.` then `GPV` each | Present |
| `get_rule(chain, name)` | `GPV Device.Firewall.Chain.{c}.Rule.{r}.` | Present |
| `remove_rule(chain, name)` | `DelObject Device.Firewall.Chain.{c}.Rule.{r}.` | Present |
| `flush_chain(chain)` | iterate `list_rules` + `DelObject` each | Present |
| `set_default_policy(chain, policy)` | `SPV Device.Firewall.Chain.{c}.DefaultAction` | Present / Absent |
| `get_default_policy(chain)` | `GPV Device.Firewall.Chain.{c}.DefaultAction` | Present / Absent |
| `get_rule_counters(chain, name)` | `GPV Device.Firewall.Chain.{c}.Rule.{r}.Stats.` | Present / Absent |
| `add_port_mapping(PortMapping)` | `AddObject Device.NAT.PortMapping.` then `SPV` (or `Device.Firewall.Chain.{i}.Rule.{i}` with `Target=Forward`) | Choose path: <NAT or Firewall> |
| `list_port_mappings()` | `GPN Device.NAT.PortMapping.` (or matching firewall path) | As above |
| `get_port_mapping(name)` | analogous | As above |
| `remove_port_mapping(name)` | `DelObject` analogous | As above |
| `set_port_mapping_enabled(name, bool)` | `SPV .Enable` | As above |
| `set_dmz_host(host)` | vendor extension `<resolved>` — or mark Absent | Present / Absent |
| `get_dmz_host()` | analogous | Present / Absent |

## firewall_zones

Status: Present / Absent on this image.
If Absent, `_Tr069Impls.firewall_zones` is omitted; UC-CPE-FW-04 parity covers `firewall` only.

## Field name canonical maps

When the probe finds vendor-extended field names, record them here so `Tr069Firewall` reads from one place:

| Canonical attribute on `FirewallRule` / `PortMapping` | TR-181 leaf parameter |
| --- | --- |
| `FirewallRule.src_cidr` | `.SourceIP` / `.SourceMask` / `.X_PRPL_SourceCIDR` (pick one) |
| ... | ... |
```

- [ ] **Step 2: Commit.**

```bash
git add examples/cpe-gateway/docs/tr181-path-mapping.md
git commit -m "docs(cpe-gateway): TR-181 path mapping derived from capability probe"
```

---

# Phase 1 — Scaffolding

The skeletons that downstream tasks fill in. After this phase, `pytest --collect-only` from the example works (collects zero scenarios because none exist yet).

**Canonical wiring reference.** This phase's testbed addressing and container-access wiring must match the existing physical RPi testbed documented at `/home/rjvisser/projects/req-tst/boardfarm-bdd/docs/examples/cpe-physical/testbed-topology.md`. Specifically:

- All containers run `network_mode: none` and are reachable over the OVS `mgmt` bridge (`192.168.55.0/24`).
- Container management IPs: `router=192.168.55.7`, `wan=192.168.55.10`, `lan=192.168.55.8`, `dhcp=192.168.55.6`, `acs=192.168.55.11`.
- Data-plane IPs on `rtr-wan` (`172.25.1.0/24`): `router=.1`, `wan=.2`, `dhcp=.20`, `acs=.40`.
- USB dongles: `enx00e04c5b7570` → `cpe-rtr` (RPi WAN), `enx00e04c327b58` → `lan-cpe` (RPi LAN).
- Container access uses `authenticated_ssh` to the mgmt IPs with credentials `root` / `bigfoot1` — not `docker exec`.

## Task 5: Plugin package skeleton + connection glue

**Files:**
- Create: `examples/cpe-gateway/vitro_plugins/cpe/pyproject.toml`
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/__init__.py`
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/__init__.py`
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/__init__.py`
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/_connect.py`
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/_linux_iface.py`
- Create: `examples/cpe-gateway/.venv-3.12/` (via uv)
- Reference patterns: `examples/sip-telephony/vitro_plugins/sip/pyproject.toml`, `examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/_connect.py`, `examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/_linux_iface.py`

- [ ] **Step 1: Create the venv and install dependencies.**

```bash
cd examples/cpe-gateway
uv venv --python 3.12 --seed .venv-3.12
source .venv-3.12/bin/activate

uv pip install vitro
uv pip install -e ../../../testprotocols/packages/testprotocols
uv pip install -e ../../../testprotocols/packages/testoperations
uv pip install -e ../../../pytest-palco       # branch: vitro (provides pytest-vitro)
uv pip install "pytest-bdd>=8.1" pytest pexpect requests
```

- [ ] **Step 2: Write the plugin `pyproject.toml`.**

```toml
# examples/cpe-gateway/vitro_plugins/cpe/pyproject.toml
[project]
name = "vitro-cpe"
version = "0.1.0"
description = "Vitro plugin for CPE gateway firewall testing (RPi prplOS + GenieACS)"
requires-python = ">=3.11"
dependencies = [
    "vitro",
    "testprotocols",
    "testoperations",
    "pexpect>=4.9",
    "requests>=2.31",  # for the GenieACS NBI client
]

[project.entry-points."vitro"]
cpe = "cpe_plugin"

[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.build_meta"
```

- [ ] **Step 3: Write the plugin entry module.**

```python
# examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/__init__.py
"""Vitro plugin for the cpe-gateway example — RPi prplOS CPE + GenieACS."""

from vitro import hookimpl

from cpe_plugin.devices.genieacs_acs import GenieacsAcs
from cpe_plugin.devices.rpi_prplos_cpe import RpiPrplosCpe


@hookimpl
def vitro_add_devices():
    """Register device types with Vitro."""
    return {
        "linux_cpe": RpiPrplosCpe,
        "linux_acs": GenieacsAcs,
    }
```

(Supporting drivers — router/WAN/LAN/provisioner — get added to this return dict in Task 25.)

- [ ] **Step 4: Empty package `__init__.py` files.**

```python
# cpe_plugin/devices/__init__.py
"""Concrete device drivers for the cpe-gateway example."""
```

```python
# cpe_plugin/devices/impls/__init__.py
"""Per-capability implementation classes used by the cpe-gateway drivers."""
```

- [ ] **Step 5: Copy `_connect.py` from sip-telephony.**

Identical contents to `examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/_connect.py`. Provides `open_console`, `close_console`, and `_normalize_prompt`. Adds support for `connection_type=serial` for the RPi serial console:

```python
# Append the serial branch inside open_console() (before the SSH/local_cmd
# branches that already exist in sip-telephony's copy). The vitro
# connection_factory supports "serial" out of the box.
if conn_type == "serial":
    kwargs.update(
        port=config["port"],
        baudrate=config.get("baudrate", 115200),
        username=config["username"],
        password=config.get("password", ""),
    )
    login_password = config.get("password")
```

(If `connection_factory` does not accept these kwargs verbatim, consult `vitro.libraries.connection_factory` and adapt — the goal is one helper that returns a logged-in `VitroPexpect` for `serial`, `authenticated_ssh`, and `local_cmd`.)

- [ ] **Step 6: Copy `_linux_iface.py` from sip-telephony.**

Identical contents — Linux interface, DHCP, and tcpdump helpers used by every driver in this plugin. Driver-specific helpers (UCI command runners) live next to the impl that uses them, not in `_linux_iface.py`.

- [ ] **Step 7: Install the plugin into the venv.**

```bash
uv pip install -e vitro_plugins/cpe
```

- [ ] **Step 8: Verify pluggy discovers it.**

```bash
python -c "from vitro import plugin_manager as pm; print({m.name for m in pm.list_name_plugin() if 'cpe_plugin' in m.name})"
```

Expected: prints `{'cpe_plugin'}` (or a set containing it).

- [ ] **Step 9: Commit.**

```bash
git add examples/cpe-gateway/vitro_plugins
git commit -m "feat(cpe-gateway): plugin package skeleton + connection glue"
```

## Task 6: Inventory + environment JSON

**Files:**
- Create: `examples/cpe-gateway/vitro_config/inventory.json`
- Create: `examples/cpe-gateway/vitro_config/environment.json`
- Reference pattern: `examples/sip-telephony/vitro_config/{inventory,environment}.json`

- [ ] **Step 1: Write `inventory.json`.**

Devices keyed by `type` strings registered in testprotocols (`linux_cpe`, `linux_acs`, ...). The RPi uses a serial console; the rest use container `local_cmd`. Substitute interface names from Task 1 and the IPs the Task 7 compose will assign.

```json
{
  "cpe-gateway": {
    "devices": [
      {
        "name": "cpe",
        "type": "linux_cpe",
        "connection_type": "serial",
        "port": "/dev/ttyUSB0",
        "baudrate": 115200,
        "username": "root",
        "password": "",
        "cwmp_device_id": "00256D-RPi4-CPE0001"
      },
      {
        "name": "acs",
        "type": "linux_acs",
        "connection_type": "authenticated_ssh",
        "ipaddr": "192.168.55.11",
        "port": 22,
        "username": "root",
        "password": "bigfoot1",
        "ipv4_addr": "172.25.1.40",
        "nbi_url": "http://172.25.1.40:7557"
      },
      {
        "name": "router",
        "type": "linux_router",
        "connection_type": "authenticated_ssh",
        "ipaddr": "192.168.55.7",
        "port": 22,
        "username": "root",
        "password": "bigfoot1",
        "ipv4_addr": "172.25.1.1"
      },
      {
        "name": "wan",
        "type": "linux_wan_server",
        "connection_type": "authenticated_ssh",
        "ipaddr": "192.168.55.10",
        "port": 22,
        "username": "root",
        "password": "bigfoot1",
        "ipv4_addr": "172.25.1.2"
      },
      {
        "name": "lan",
        "type": "linux_lan_client",
        "connection_type": "authenticated_ssh",
        "ipaddr": "192.168.55.8",
        "port": 22,
        "username": "root",
        "password": "bigfoot1"
      },
      {
        "name": "provisioner",
        "type": "linux_provisioner",
        "connection_type": "authenticated_ssh",
        "ipaddr": "192.168.55.6",
        "port": 22,
        "username": "root",
        "password": "bigfoot1",
        "ipv4_addr": "172.25.1.20"
      }
    ]
  }
}
```

(IPs and credentials match `boardfarm-bdd/docs/examples/cpe-physical/testbed-topology.md`. The LAN container has no fixed data-plane IP — it gets DHCP from the RPi's `br-lan`.)

- [ ] **Step 2: Write `environment.json`.**

```json
{
  "environment_def": {
    "cpe": {
      "wan_iface": "eth1",
      "lan_iface": "br-lan",
      "default_zones": ["wan", "lan"]
    },
    "acs": {
      "nbi_url": "http://172.25.1.40:7557",
      "cwmp_url": "http://172.25.1.40:7547"
    },
    "networks": {
      "mgmt":    "192.168.55.0/24",
      "cpe_rtr": "10.1.1.0/24",
      "lan_cpe": "DHCP-from-RPi",
      "rtr_wan": "172.25.1.0/24"
    }
  }
}
```

- [ ] **Step 3: Commit.**

```bash
git add examples/cpe-gateway/vitro_config
git commit -m "feat(cpe-gateway): inventory + environment configuration"
```

## Task 7: Raikou compose + config

**Files:**
- Create: `examples/cpe-gateway/raikou/docker-compose-cpe.yaml`
- Create: `examples/cpe-gateway/raikou/config_cpe.json`
- Reference patterns: `examples/sip-telephony/raikou/docker-compose-sip.yaml`, **and the canonical physical RPi testbed at `/home/rjvisser/projects/req-tst/boardfarm-bdd/raikou/docker-compose-openwrt.yaml` + `/home/rjvisser/projects/req-tst/boardfarm-bdd/raikou/config_openwrt.json`** — the latter is the source of truth for image tags, container entry-script env vars (e.g. `CONTAINER_IP=192.168.55.X`), the mgmt-bridge attachment pattern, and the USB-dongle parent wiring. Copy its structure and prune any sip-related services not needed here.

- [ ] **Step 1: Write `docker-compose-cpe.yaml`.**

Every container is `network_mode: none` and reachable over the `mgmt` bridge at `192.168.55.0/24` (SSH; root/bigfoot1). The data-plane IPs land on `rtr-wan` per the boardfarm-bdd cpe-physical doc. Skeleton (cross-check every image tag against `docs/image-versions.md` and the boardfarm-bdd compose):

```yaml
# examples/cpe-gateway/raikou/docker-compose-cpe.yaml
name: vitro-bdd-cpe

services:
  raikou:
    image: ghcr.io/ketantewari/raikou/orchestrator:v1
    network_mode: host
    privileged: true
    volumes:
      - ./config_cpe.json:/config/config.json:ro
      - /var/run/docker.sock:/var/run/docker.sock
    environment:
      RAIKOU_CONFIG: /config/config.json

  router:
    image: ghcr.io/alottabits/test-components/router:v1.2.0
    container_name: router
    network_mode: none
    cap_add: [NET_ADMIN]

  wan:
    image: ghcr.io/alottabits/test-components/wan:v1.2.0
    container_name: wan
    network_mode: none
    cap_add: [NET_ADMIN]

  dhcp:
    image: ghcr.io/alottabits/test-components/dhcp:v1.2.0
    container_name: dhcp
    network_mode: none
    cap_add: [NET_ADMIN]

  lan:
    image: ghcr.io/alottabits/test-components/lan:v1.2.0
    container_name: lan
    network_mode: none
    cap_add: [NET_ADMIN]

  acs:
    image: ghcr.io/alottabits/test-components/acs:v1.2.0
    container_name: acs
    network_mode: none
    cap_add: [NET_ADMIN]
    environment:
      MONGO_URL: mongodb://mongo:27017/genieacs
    depends_on: [mongo]

  mongo:
    image: mongo:4.4
    container_name: mongo
    network_mode: none
```

(`container_name` is set explicitly so the `docker exec -i <name>` inventory entries from Task 6 resolve regardless of compose-project prefixing.)

- [ ] **Step 2: Write `config_cpe.json` (Raikou OVS topology).**

```json
{
  "bridges": {
    "mgmt":    {"cidr": "192.168.55.0/24"},
    "cpe-rtr": {"cidr": "10.1.1.0/24"},
    "lan-cpe": {},
    "rtr-wan": {"cidr": "172.25.1.0/24"}
  },
  "attachments": [
    {"container": "router", "bridges": ["cpe-rtr", "rtr-wan"]},
    {"container": "wan",    "bridges": ["rtr-wan"]},
    {"container": "dhcp",   "bridges": ["rtr-wan"]},
    {"container": "lan",    "bridges": ["lan-cpe"]},
    {"container": "acs",    "bridges": ["rtr-wan"]},
    {"physical":  "enx00e04c327b58", "bridges": ["lan-cpe"]},
    {"physical":  "enx00e04c5b7570", "bridges": ["cpe-rtr"]}
  ]
}
```

(Raikou is network-only — no DNS or NTP here.)

- [ ] **Step 3: Bring it up and verify the bridges exist.**

```bash
docker compose -p vitro-bdd-cpe -f raikou/docker-compose-cpe.yaml up -d
sleep 30
sudo ovs-vsctl list-br
docker compose -p vitro-bdd-cpe -f raikou/docker-compose-cpe.yaml down
```

Expected: `mgmt`, `cpe-rtr`, `lan-cpe`, `rtr-wan` all listed by `ovs-vsctl`.

- [ ] **Step 4: Commit.**

```bash
git add examples/cpe-gateway/raikou
git commit -m "feat(cpe-gateway): raikou compose + OVS topology"
```

## Task 8: pytest plumbing

**Files:**
- Create: `examples/cpe-gateway/test_suites/pytest_fw/conftest.py`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/pytest.ini`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/test_cpe_gateway.py`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/unit/__init__.py`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/step_defs/__init__.py`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/features/.gitkeep`
- Create: `examples/cpe-gateway/test_suites/system_use_cases/.gitkeep`
- Reference pattern: `examples/sip-telephony/test_suites/pytest_fw/{conftest.py,pytest.ini,test_sip.py}`

- [ ] **Step 1: Write `pytest.ini`.**

```ini
[pytest]
bdd_features_base_dir = features
markers =
    live: integration test against the running testbed (skipped by default)
```

- [ ] **Step 2: Write `conftest.py`.**

Start with the minimal version below (no DB-hygiene fixtures needed for this example — UC-CPE-FW-05 reboots the CPE itself, which is the only stateful actor). The AST-based step-def auto-discovery from `examples/sip-telephony/test_suites/pytest_fw/conftest.py` is **required** because step files import `pytest_bdd` decorators directly rather than being scoped via `scenarios()` filenames. Copy the full discovery block (`_extract_step_decorators_from_source`, `_discover_and_register_step_definitions`, and the trailing call) from sip-telephony verbatim — it's framework plumbing, not project-specific.

```python
"""pytest-bdd conftest.py — wires up pytest-vitro fixtures + auto-discovers step defs."""

from pytest_vitro.vitro_fixtures import (
    bf_context,
    device_manager,
    vitro_config,
)

# Re-export fixtures so pytest discovers them across the suite.
__all__ = ["bf_context", "device_manager", "vitro_config"]


# --- AST-based step-def auto-discovery -----------------------------------
# (Copied verbatim from examples/sip-telephony/test_suites/pytest_fw/conftest.py.)
# Discovery starts: see _discover_and_register_step_definitions().
# Discovery ends:   the trailing _discover_and_register_step_definitions() call.
```

- [ ] **Step 3: Write the scenario loader.**

```python
# test_suites/pytest_fw/test_cpe_gateway.py
"""Test file to execute all BDD scenarios from feature files.

Step definitions are automatically discovered and registered by conftest.py.
"""

from pathlib import Path

from pytest_bdd import scenarios

TESTS_DIR = Path(__file__).parent
FEATURES_DIR = TESTS_DIR / "features"

FEATURE_PATHS = [str(f.absolute()) for f in FEATURES_DIR.glob("*.feature")]

scenarios(*FEATURE_PATHS)
```

- [ ] **Step 4: Create empty package files.**

```python
# test_suites/pytest_fw/unit/__init__.py
"""Unit tests for cpe-gateway drivers and step helpers."""
```

```python
# test_suites/pytest_fw/step_defs/__init__.py
"""Step definitions for cpe-gateway BDD scenarios."""
```

- [ ] **Step 5: `.gitkeep` files for empty dirs.**

```bash
mkdir -p test_suites/pytest_fw/features
mkdir -p test_suites/system_use_cases
touch test_suites/pytest_fw/features/.gitkeep
touch test_suites/system_use_cases/.gitkeep
```

- [ ] **Step 6: Verify collection.**

```bash
pytest test_suites/pytest_fw/ --collect-only
```

Expected: zero scenarios collected, exit 0 (no failures because no features exist yet).

- [ ] **Step 7: Commit.**

```bash
git add examples/cpe-gateway/test_suites
git commit -m "feat(cpe-gateway): pytest-bdd scaffolding"
```

---

# Phase 2 — ACS driver (GenieacsAcs satisfies AcsDevice)

`AcsDevice` (from `testprotocols.devices.infra`) declares `tr069_server`, `pcap`, `file_transfer`, and `packet_filter`. `Tr069Server` (in `testprotocols.tr069_server`) has CWMP RPCs plus three ACS-state methods (`list_cpes`, `delete_cpe_record`, `get_cpe_connection_status`) returning the `CpeConnectionStatus` dataclass from `testprotocols.models.tr069`.

**Note on signatures:** the canonical `Tr069Server` Protocol uses keyword `cpe_id` arguments, default-valued `CommandKey`/`param_key`, and a specific `Download(url, filetype, targetfilename, filesize, ...)` shape. Every test and impl in this phase MUST match those signatures — re-read `testprotocols/packages/testprotocols/src/testprotocols/tr069_server.py` before writing code.

## Task 9: GenieacsAcs skeleton + structural-satisfaction test

**Files:**
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/genieacs_acs.py`
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/genieacs.py`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_genieacs_acs.py`

- [ ] **Step 1: Write the failing structural-satisfaction test.**

```python
# test_suites/pytest_fw/unit/test_genieacs_acs.py
from argparse import Namespace

from testprotocols.devices.infra import AcsDevice


def test_genieacs_acs_satisfies_acs_device_archetype():
    """The driver must structurally satisfy AcsDevice — every required
    attribute (tr069_server, pcap, file_transfer, packet_filter) is
    present after __init__. Presence is checked at runtime; signature
    shape is verified by the type checker."""
    from cpe_plugin.devices.genieacs_acs import GenieacsAcs

    config = {
        "name": "acs",
        "connection_type": "authenticated_ssh",
        "ipaddr": "192.168.55.11",
        "port": 22,
        "username": "root",
        "password": "bigfoot1",
        "ipv4_addr": "172.25.1.40",
        "nbi_url": "http://172.25.1.40:7557",
    }
    cmdline = Namespace(save_console_logs="")

    driver = GenieacsAcs.__new__(GenieacsAcs)  # bypass __init__'s connect
    GenieacsAcs.__init__(driver, config, cmdline)

    assert isinstance(driver, AcsDevice), "missing one or more AcsDevice attributes"
```

- [ ] **Step 2: Run to confirm failure.**

```bash
pytest test_suites/pytest_fw/unit/test_genieacs_acs.py::test_genieacs_acs_satisfies_acs_device_archetype -v
```

Expected: `ModuleNotFoundError` on `cpe_plugin.devices.genieacs_acs`.

- [ ] **Step 3: Write minimal impls in `impls/genieacs.py`.**

Just enough that the structural check passes. Real method bodies come in Tasks 10–13. Method signatures MUST match `testprotocols.tr069_server.Tr069Server` exactly (re-read it before writing):

```python
# cpe_plugin/devices/impls/genieacs.py
"""Per-capability implementations for the GenieACS-backed ACS driver."""

from typing import Any

from testprotocols.models.tr069 import CpeConnectionStatus


class GenieacsTr069Server:
    """Implements Tr069Server over the GenieACS NBI (REST task queue)."""

    def __init__(self, device: Any) -> None:
        self._device = device

    # CWMP RPCs — bodies in Tasks 10–11
    def GPV(self, param, timeout=None, cpe_id=None): raise NotImplementedError
    def SPV(self, param_value, timeout=None, cpe_id=None): raise NotImplementedError
    def GPA(self, param, cpe_id=None): raise NotImplementedError
    def SPA(self, param, notification_param=True, access_param=False, access_list=None, cpe_id=None): raise NotImplementedError
    def FactoryReset(self, cpe_id=None): raise NotImplementedError
    def Reboot(self, CommandKey="reboot", cpe_id=None): raise NotImplementedError
    def AddObject(self, param, param_key="", cpe_id=None): raise NotImplementedError
    def DelObject(self, param, param_key="", cpe_id=None): raise NotImplementedError
    def GPN(self, param, next_level, timeout=None, cpe_id=None): raise NotImplementedError
    def ScheduleInform(self, CommandKey="Test", DelaySeconds=20, cpe_id=None): raise NotImplementedError
    def GetRPCMethods(self, cpe_id=None): raise NotImplementedError
    def Download(
        self, url, filetype="1 Firmware Upgrade Image", targetfilename="",
        filesize=200, username="", password="", commandkey="",
        delayseconds=10, successurl="", failureurl="", cpe_id=None,
    ): raise NotImplementedError
    def provision_cpe_via_tr069(self, tr069provision_api_list, cpe_id): raise NotImplementedError

    # ACS-side state — bodies in Task 12
    def list_cpes(self, criteria=None): raise NotImplementedError
    def delete_cpe_record(self, cpe_id): raise NotImplementedError
    def get_cpe_connection_status(self, cpe_id) -> CpeConnectionStatus: raise NotImplementedError


class HostPacketFilter:
    """ACS host iptables — for hardening the ACS box itself, not CPE management."""
    def __init__(self, device): self._device = device


class TcpdumpCapture:
    def __init__(self, device): self._device = device


class ScpFileTransfer:
    def __init__(self, device): self._device = device
```

- [ ] **Step 4: Write the driver class.**

```python
# cpe_plugin/devices/genieacs_acs.py
"""Driver for the GenieACS Auto-Configuration Server.

Structurally satisfies testprotocols.devices.infra.AcsDevice. The TR-069 NBI
(REST task queue at /devices/{id}/tasks) is the driver-internal transport;
tests see only the AcsDevice surface.
"""

from __future__ import annotations

import logging
from argparse import Namespace

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect

from ._connect import close_console, open_console
from .impls.genieacs import (
    GenieacsTr069Server,
    HostPacketFilter,
    ScpFileTransfer,
    TcpdumpCapture,
)

logger = logging.getLogger(__name__)


class GenieacsAcs(VitroDevice):
    """GenieACS driver — TR-069 NBI in front of MongoDB-backed inventory."""

    device_type = "linux_acs"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._acs_url: str = config.get(
            "nbi_url", f"http://{config.get('ipv4_addr', '127.0.0.1')}:7557"
        )

        self.tr069_server  = GenieacsTr069Server(self)
        self.packet_filter = HostPacketFilter(self)
        self.pcap          = TcpdumpCapture(self)
        self.file_transfer = ScpFileTransfer(self)

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        logger.info("%s booted", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        logger.info("%s configure (noop)", self.device_name)

    def close(self) -> None:
        close_console(self._console)
        self._console = None

    def execute_command(self, cmd: str, timeout: int = -1) -> str:
        if self._console is None:
            raise RuntimeError(f"{self.device_name}: not connected")
        return self._console.execute_command(cmd, timeout=timeout)
```

- [ ] **Step 5: Run the test — expect PASS.**

```bash
pytest test_suites/pytest_fw/unit/test_genieacs_acs.py::test_genieacs_acs_satisfies_acs_device_archetype -v
```

- [ ] **Step 6: Commit.**

```bash
git add examples/cpe-gateway/vitro_plugins examples/cpe-gateway/test_suites
git commit -m "feat(cpe-gateway): GenieacsAcs skeleton structurally satisfies AcsDevice"
```

## Task 10: GenieacsTr069Server — core CWMP RPCs (group 1)

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/genieacs.py`
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_genieacs_acs.py`

Methods in this group: `GPV`, `SPV`, `AddObject`, `DelObject`, `Reboot`. They cover the operations UC-CPE-FW-02..05 actually drive.

- [ ] **Step 1: Write the failing tests.**

Append to `test_genieacs_acs.py`:

```python
from unittest.mock import MagicMock, patch


@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_gpv_posts_get_parameter_values_task(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.post.return_value = MagicMock(status_code=200, json=lambda: [])
    mock_requests.get.return_value = MagicMock(
        status_code=200,
        json=lambda: {"_parameters": {"Device.DeviceInfo.SerialNumber": {"_value": "SN42"}}},
    )

    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    result = server.GPV(["Device.DeviceInfo.SerialNumber"], cpe_id="CPE-1")

    mock_requests.post.assert_called_once()
    args, kwargs = mock_requests.post.call_args
    assert args[0].endswith("/devices/CPE-1/tasks")
    body = kwargs["json"]
    assert body["name"] == "getParameterValues"
    assert body["parameterNames"] == ["Device.DeviceInfo.SerialNumber"]
    # GPV returns list[dict[str, Any]] per the Tr069Server protocol.
    assert any(d.get("Device.DeviceInfo.SerialNumber") == "SN42" for d in result)


@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_spv_posts_set_parameter_values_task(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.post.return_value = MagicMock(status_code=200, json=lambda: [])
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    server.SPV(
        [{"name": "Device.WiFi.SSID.1.SSID", "value": "test", "type": "xsd:string"}],
        cpe_id="CPE-1",
    )

    body = mock_requests.post.call_args.kwargs["json"]
    assert body["name"] == "setParameterValues"
    assert body["parameterValues"][0][0] == "Device.WiFi.SSID.1.SSID"
    assert body["parameterValues"][0][1] == "test"


@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_add_object_returns_instance_path(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.post.return_value = MagicMock(status_code=200, json=lambda: [])
    mock_requests.get.return_value = MagicMock(
        status_code=200,
        json=lambda: {"_parameters": {"Device.Firewall.Chain.1.Rule.5.": {"_object": True}}},
    )
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    result = server.AddObject("Device.Firewall.Chain.1.Rule.", cpe_id="CPE-1")

    body = mock_requests.post.call_args.kwargs["json"]
    assert body["name"] == "addObject"
    assert body["objectName"] == "Device.Firewall.Chain.1.Rule."
    # Returned list[dict] carries the new instance path.
    assert any("Device.Firewall.Chain.1.Rule.5." in d.get("instance", "") for d in result)


@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_del_object_posts_deleteObject_task(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.post.return_value = MagicMock(status_code=200, json=lambda: [])
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    server.DelObject("Device.Firewall.Chain.1.Rule.5.", cpe_id="CPE-1")

    body = mock_requests.post.call_args.kwargs["json"]
    assert body["name"] == "deleteObject"
    assert body["objectName"] == "Device.Firewall.Chain.1.Rule.5."


@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_reboot_posts_reboot_task(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.post.return_value = MagicMock(status_code=200, json=lambda: [])
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    server.Reboot(cpe_id="CPE-1")

    body = mock_requests.post.call_args.kwargs["json"]
    assert body["name"] == "reboot"
```

- [ ] **Step 2: Run — expect 5 failures (NotImplementedError).**

```bash
pytest test_suites/pytest_fw/unit/test_genieacs_acs.py -v \
  -k "gpv or spv or add_object or del_object or reboot"
```

- [ ] **Step 3: Implement the five methods.**

```python
# In impls/genieacs.py — replace the stubs.
import requests

# ... existing imports ...


class GenieacsTr069Server:
    def __init__(self, device):
        self._device = device

    def _post_task(self, cpe_id, body, timeout=30):
        url = f"{self._device._acs_url}/devices/{cpe_id}/tasks"
        resp = requests.post(url, json=body, timeout=timeout)
        resp.raise_for_status()
        return resp.json() if resp.text else []

    def _get_device(self, cpe_id):
        resp = requests.get(f"{self._device._acs_url}/devices/{cpe_id}", timeout=10)
        resp.raise_for_status()
        return resp.json()

    def GPV(self, param, timeout=None, cpe_id=None):
        names = [param] if isinstance(param, str) else list(param)
        self._post_task(cpe_id, {"name": "getParameterValues", "parameterNames": names}, timeout or 30)
        doc = self._get_device(cpe_id)
        params = doc.get("_parameters", {})
        return [
            {n: (params.get(n, {}) or {}).get("_value")} for n in names
        ]

    def SPV(self, param_value, timeout=None, cpe_id=None):
        items = [param_value] if isinstance(param_value, dict) else list(param_value)
        pvalues = [
            [p["name"], p["value"], p.get("type", "xsd:string")] for p in items
        ]
        self._post_task(cpe_id, {"name": "setParameterValues", "parameterValues": pvalues}, timeout or 30)
        return 0

    def AddObject(self, param, param_key="", cpe_id=None):
        self._post_task(cpe_id, {"name": "addObject", "objectName": param})
        doc = self._get_device(cpe_id)
        prefix = param
        instances = sorted(
            (k for k, v in doc.get("_parameters", {}).items()
             if k.startswith(prefix) and isinstance(v, dict) and v.get("_object")),
            key=lambda k: int(k[len(prefix):].rstrip(".")),
        )
        return [{"instance": instances[-1]}] if instances else []

    def DelObject(self, param, param_key="", cpe_id=None):
        self._post_task(cpe_id, {"name": "deleteObject", "objectName": param})
        return []

    def Reboot(self, CommandKey="reboot", cpe_id=None):
        self._post_task(cpe_id, {"name": "reboot", "commandKey": CommandKey})
        return []
```

- [ ] **Step 4: Run — expect PASS.**

```bash
pytest test_suites/pytest_fw/unit/test_genieacs_acs.py -v \
  -k "gpv or spv or add_object or del_object or reboot"
```

- [ ] **Step 5: Commit.**

```bash
git commit -am "feat(cpe-gateway): GenieacsTr069Server core RPCs (GPV/SPV/AddObject/DelObject/Reboot)"
```

## Task 11: GenieacsTr069Server — remaining CWMP RPCs (group 2)

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/genieacs.py`
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_genieacs_acs.py`

Methods: `GPA`, `SPA`, `FactoryReset`, `GPN`, `ScheduleInform`, `GetRPCMethods`, `Download`, `provision_cpe_via_tr069`.

- [ ] **Step 1: Tabular contract for the remaining seven methods.**

| Method | GenieACS task `name` | Extra body fields |
| --- | --- | --- |
| `GPA(param, cpe_id=None)` | `"getParameterAttributes"` | `parameterNames: list` |
| `SPA(param, ..., cpe_id=None)` | `"setParameterAttributes"` | `parameterAttributes: [[name, notification, accessList], ...]` |
| `FactoryReset(cpe_id=None)` | `"factoryReset"` | — |
| `GPN(param, next_level, ..., cpe_id=None)` | `"getParameterNames"` | `parameterPath: str`, `nextLevel: bool` |
| `ScheduleInform(CommandKey="Test", DelaySeconds=20, cpe_id=None)` | `"scheduleInform"` | `delaySeconds: int`, `commandKey: str` |
| `GetRPCMethods(cpe_id=None)` | `"getRPCMethods"` | — |
| `Download(url, filetype, ..., cpe_id=None)` | `"download"` | `fileType: str`, `url: str`, plus passthrough kwargs |
| `provision_cpe_via_tr069(api_list, cpe_id)` | n/a — iterate `api_list` and dispatch each entry | helper, not a single task |

- [ ] **Step 2: Write the failing tests.**

One test per method. Example template (write all seven, varying only the method call and body assertions per the table):

```python
@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_gpa_posts_get_parameter_attributes_task(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.post.return_value = MagicMock(status_code=200, json=lambda: [])
    mock_requests.get.return_value = MagicMock(
        status_code=200,
        json=lambda: {"_parameters": {"Device.DeviceInfo.SerialNumber": {"_value": "SN42"}}},
    )
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    server.GPA("Device.DeviceInfo.SerialNumber", cpe_id="CPE-1")

    body = mock_requests.post.call_args.kwargs["json"]
    assert body["name"] == "getParameterAttributes"
    assert body["parameterNames"] == ["Device.DeviceInfo.SerialNumber"]
```

For `provision_cpe_via_tr069`, write one test that asserts the helper iterates a 2-entry list and dispatches one `SPV` then one `Reboot`:

```python
@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_provision_cpe_dispatches_each_api_call(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.post.return_value = MagicMock(status_code=200, json=lambda: [])
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))

    server.provision_cpe_via_tr069(
        [
            {"SPV": [{"name": "Device.WiFi.SSID.1.SSID", "value": "lab", "type": "xsd:string"}]},
            {"Reboot": []},
        ],
        cpe_id="CPE-1",
    )

    posted_task_names = [c.kwargs["json"]["name"] for c in mock_requests.post.call_args_list]
    assert posted_task_names == ["setParameterValues", "reboot"]
```

- [ ] **Step 3: Run — expect 7 failures.**

```bash
pytest test_suites/pytest_fw/unit/test_genieacs_acs.py -v \
  -k "gpa or spa or factory or gpn or schedule_inform or rpc_methods or download or provision"
```

- [ ] **Step 4: Implement the seven methods.**

Each is the same pattern as Task 10: build the GenieACS task body and `_post_task`. `provision_cpe_via_tr069` iterates the list and dispatches based on the dict key. `Download` accepts all keyword arguments from the canonical signature and maps them into the GenieACS body (`fileType`, `url`, `targetFileName`, `fileSize`, `username`, `password`, `commandKey`, `delaySeconds`, `successUrl`, `failureUrl`).

- [ ] **Step 5: Run — expect PASS.**

```bash
pytest test_suites/pytest_fw/unit/test_genieacs_acs.py -v
```

- [ ] **Step 6: Commit.**

```bash
git commit -am "feat(cpe-gateway): GenieacsTr069Server remaining CWMP RPCs"
```

## Task 12: GenieacsTr069Server — ACS-state methods

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/genieacs.py`
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_genieacs_acs.py`

Methods: `list_cpes`, `delete_cpe_record`, `get_cpe_connection_status`. These map to GenieACS NBI inventory endpoints (not the task queue) and return the `CpeConnectionStatus` dataclass — **read `testprotocols/packages/testprotocols/src/testprotocols/models/tr069.py` first**; the dataclass has fields `online`, `last_inform_time`, `cached_manufacturer`, `cached_model`, `cached_serial_number`, `cached_hardware_version`, `cached_software_version`. Do not invent fields.

- [ ] **Step 1: Write the failing tests.**

```python
@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_list_cpes_returns_ids_from_devices_endpoint(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [{"_id": "CPE-1"}, {"_id": "CPE-2"}],
    )
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    ids = server.list_cpes()

    assert ids == ["CPE-1", "CPE-2"]
    assert mock_requests.get.call_args.args[0].endswith("/devices")


@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_list_cpes_passes_query_filter(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.get.return_value = MagicMock(status_code=200, json=lambda: [])
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    server.list_cpes(criteria={"_lastInform": {"$gt": "2026-01-01"}})

    call_url = mock_requests.get.call_args.args[0]
    assert "query=" in call_url


@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_delete_cpe_record_issues_DELETE(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server

    mock_requests.delete.return_value = MagicMock(status_code=200)
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    assert server.delete_cpe_record("CPE-1") is True

    assert mock_requests.delete.call_args.args[0].endswith("/devices/CPE-1")


@patch("cpe_plugin.devices.impls.genieacs.requests")
def test_get_cpe_connection_status_returns_dataclass(mock_requests):
    from cpe_plugin.devices.impls.genieacs import GenieacsTr069Server
    from testprotocols.models.tr069 import CpeConnectionStatus

    mock_requests.get.return_value = MagicMock(
        status_code=200,
        json=lambda: {
            "_id": "CPE-1",
            "_lastInform": "2026-05-12T10:00:00Z",
            "_parameters": {
                "Device.DeviceInfo.SerialNumber":     {"_value": "SN42"},
                "Device.DeviceInfo.Manufacturer":     {"_value": "PrplFoundation"},
                "Device.DeviceInfo.ModelName":        {"_value": "RPi4-CPE"},
                "Device.DeviceInfo.HardwareVersion":  {"_value": "Rev1"},
                "Device.DeviceInfo.SoftwareVersion":  {"_value": "prplOS-3.0"},
            },
        },
    )
    server = GenieacsTr069Server(device=MagicMock(_acs_url="http://acs:7557"))
    status = server.get_cpe_connection_status("CPE-1")

    assert isinstance(status, CpeConnectionStatus)
    assert status.online is True
    assert status.cached_serial_number == "SN42"
    assert status.cached_manufacturer == "PrplFoundation"
    assert status.cached_model == "RPi4-CPE"
```

- [ ] **Step 2: Run — expect 4 failures.**

- [ ] **Step 3: Implement the three methods.**

```python
import json
from datetime import datetime, timezone
from urllib.parse import urlencode


def list_cpes(self, criteria=None):
    url = f"{self._device._acs_url}/devices"
    if criteria is not None:
        url = f"{url}?{urlencode({'query': json.dumps(criteria)})}"
    resp = requests.get(url, timeout=10)
    resp.raise_for_status()
    return [doc["_id"] for doc in resp.json()]


def delete_cpe_record(self, cpe_id):
    resp = requests.delete(f"{self._device._acs_url}/devices/{cpe_id}", timeout=10)
    return resp.status_code in (200, 204)


def get_cpe_connection_status(self, cpe_id):
    from testprotocols.models.tr069 import CpeConnectionStatus

    doc = self._get_device(cpe_id)
    last_inform_raw = doc.get("_lastInform")
    last_inform = None
    online = False
    if last_inform_raw:
        last_inform = datetime.fromisoformat(last_inform_raw.replace("Z", "+00:00"))
        # Treat as online if the last inform was within the last 5 minutes.
        online = (datetime.now(timezone.utc) - last_inform).total_seconds() < 300

    def _p(name):
        return (doc.get("_parameters", {}).get(name, {}) or {}).get("_value")

    return CpeConnectionStatus(
        online=online,
        last_inform_time=last_inform,
        cached_manufacturer=_p("Device.DeviceInfo.Manufacturer"),
        cached_model=_p("Device.DeviceInfo.ModelName"),
        cached_serial_number=_p("Device.DeviceInfo.SerialNumber"),
        cached_hardware_version=_p("Device.DeviceInfo.HardwareVersion"),
        cached_software_version=_p("Device.DeviceInfo.SoftwareVersion"),
    )
```

- [ ] **Step 4: Run — expect PASS.**

- [ ] **Step 5: Commit.**

```bash
git commit -am "feat(cpe-gateway): GenieacsTr069Server ACS-state methods"
```

## Task 13: HostPacketFilter + TcpdumpCapture + ScpFileTransfer

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/genieacs.py`
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_genieacs_acs.py`

These three drive the ACS box's own host (not the CPE). Implementations are simpler: shell into the ACS, run `iptables` / `tcpdump` / `scp`.

- [ ] **Step 1: Write tests.**

Mock `device.execute_command`; assert the shell commands assembled are correct. Read the canonical `PacketFilter` / `PcapCapture` / `FileTransfer` Protocols in `testprotocols/packages/testprotocols/src/testprotocols/{packet_filter,pcap_capture,file_transfer}.py` for the exact method signatures.

```python
def test_host_packet_filter_add_rule_runs_iptables():
    from cpe_plugin.devices.impls.genieacs import HostPacketFilter
    from testprotocols.models.firewall import FirewallRule

    device = MagicMock()
    device.execute_command.return_value = ""
    pf = HostPacketFilter(device)
    pf.add_rule(
        "INPUT",
        FirewallRule(
            name="block-foo",
            action="deny",
            protocol="tcp",
            src_cidr="10.0.0.5/32",
            dst_cidr="0.0.0.0/0",
            dst_port="any",
        ),
    )

    cmd = device.execute_command.call_args.args[0]
    assert cmd.startswith("iptables -A INPUT")
    assert "-s 10.0.0.5/32" in cmd
    assert "-j DROP" in cmd


def test_tcpdump_capture_start_writes_pcap_in_background():
    from cpe_plugin.devices.impls.genieacs import TcpdumpCapture

    device = MagicMock()
    cap = TcpdumpCapture(device)
    handle = cap.start_capture(interface="eth0", output_path="/tmp/x.pcap")

    cmd = device.execute_command.call_args.args[0]
    assert "tcpdump -i eth0" in cmd
    assert "/tmp/x.pcap" in cmd
    assert handle is not None  # impl returns something used by stop_capture
```

- [ ] **Step 2: Run — expect failures.**

- [ ] **Step 3: Implement.**

Implement only the subset of each Protocol that this example actually uses. `HostPacketFilter.add_rule` only; other methods may stay as `raise NotImplementedError` with a clear message. `TcpdumpCapture.start_capture`/`stop_capture` from `start_tcpdump`/`stop_tcpdump` in `_linux_iface.py`. `ScpFileTransfer.get_file` via `subprocess.run(["scp", ...])` against the ACS container.

- [ ] **Step 4: Run — expect PASS.**

- [ ] **Step 5: Commit.**

```bash
git commit -am "feat(cpe-gateway): GenieACS host-firewall / pcap / file-transfer impls"
```

## Task 14: ACS bring-up smoke test

**Files:**
- Create: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_genieacs_acs_live.py`

This task validates the GenieacsAcs driver against the live ACS container, not just mocks. Marked `live` so unit-only runs skip it.

- [ ] **Step 1: Bring up the partial testbed (ACS + Mongo only).**

```bash
docker compose -p vitro-bdd-cpe -f raikou/docker-compose-cpe.yaml up -d acs mongo raikou
sleep 30
```

- [ ] **Step 2: Write a live integration test.**

```python
# test_suites/pytest_fw/unit/test_genieacs_acs_live.py
"""Live integration smoke. Requires the ACS + Mongo containers running.

Run with:
    pytest test_suites/pytest_fw/unit/test_genieacs_acs_live.py -v -m live
"""
from argparse import Namespace

import pytest


@pytest.mark.live
def test_list_cpes_against_live_acs():
    from cpe_plugin.devices.genieacs_acs import GenieacsAcs

    config = {
        "name": "acs",
        "connection_type": "authenticated_ssh",
        "ipaddr": "192.168.55.11",
        "port": 22,
        "username": "root",
        "password": "bigfoot1",
        "ipv4_addr": "172.25.1.40",
        "nbi_url": "http://172.25.1.40:7557",
    }
    cmdline = Namespace(save_console_logs="")
    acs = GenieacsAcs.__new__(GenieacsAcs)
    GenieacsAcs.__init__(acs, config, cmdline)

    # No CPEs registered yet — expect an empty list, not a connection error.
    assert acs.tr069_server.list_cpes() == []
```

- [ ] **Step 3: Run the live test.**

```bash
pytest test_suites/pytest_fw/unit/test_genieacs_acs_live.py -v -m live
```

Expected: PASS.

- [ ] **Step 4: Bring the partial testbed down.**

```bash
docker compose -p vitro-bdd-cpe -f raikou/docker-compose-cpe.yaml down
```

- [ ] **Step 5: Commit.**

```bash
git add examples/cpe-gateway/test_suites
git commit -m "test(cpe-gateway): live smoke for GenieACS NBI"
```

---

# Phase 3 — CPE driver: UCI route

The CPE driver subclasses `VitroDevice` and exposes two routes: `uci` (default) and `tr069`. This phase builds the UCI route, which has full kernel access (white-box).

## Task 15: Plugin-local route Protocols + RpiPrplosCpe skeleton

**Files:**
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/_routes.py`
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/rpi_prplos_cpe.py`
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/uci.py`
- Create: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/tr069.py`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_rpi_prplos_cpe.py`

`CpeDevice` (in `testprotocols.devices.cpe`) is a large archetype — it requires `tr069_client`, `device_management`, `device_lifecycle`, `hw_console`, the full Wi-Fi stack (`wifi_radio`, `wifi_bss`, `wifi_stations`, `wifi_rf`, `wifi_transitions`, `wifi_onboarding`), `ip_interface`, `ip_routing`, `firewall`, `nat`, `conntrack`, `firewall_zones`, and `ntp_client`. Wi-Fi capabilities are out of scope for v1; assign attribute stubs that satisfy `isinstance` checks but raise `NotImplementedError` on first call.

- [ ] **Step 1: Write the failing test.**

```python
# test_suites/pytest_fw/unit/test_rpi_prplos_cpe.py
from argparse import Namespace


def test_rpi_prplos_cpe_satisfies_cpe_device_archetype():
    from testprotocols.devices.cpe import CpeDevice
    from cpe_plugin.devices.rpi_prplos_cpe import RpiPrplosCpe

    config = {
        "name": "cpe",
        "connection_type": "serial",
        "port": "/dev/ttyUSB0",
        "baudrate": 115200,
        "username": "root",
        "password": "",
        "cwmp_device_id": "00256D-RPi4-CPE0001",
    }
    cmdline = Namespace(save_console_logs="")

    driver = RpiPrplosCpe.__new__(RpiPrplosCpe)
    RpiPrplosCpe.__init__(driver, config, cmdline)

    # Default-route attributes exist:
    for attr in ("firewall", "firewall_zones"):
        assert hasattr(driver, attr), f"missing default-route alias {attr!r}"

    # Routes are discoverable:
    assert driver.routes == ("uci", "tr069")
    assert driver.default_route == "uci"
    assert hasattr(driver, "uci")
    assert hasattr(driver, "tr069")

    # Full CpeDevice archetype satisfied (stubs OK for Wi-Fi etc).
    assert isinstance(driver, CpeDevice), "RpiPrplosCpe must structurally satisfy CpeDevice"
```

- [ ] **Step 2: Write `_routes.py` with the plugin-local route Protocols.**

```python
# cpe_plugin/devices/_routes.py
"""Plugin-local route Protocols for the RpiPrplosCpe driver.

These never live in testprotocols (route Protocols are a driver-side
concern). The UCI route claims a richer level (FirewallWhiteBox) because
UCI implies kernel access; the TR-069 route stays at the black-box
Firewall level.
"""

from typing import Protocol, runtime_checkable

from testprotocols.firewall import Firewall, FirewallWhiteBox
from testprotocols.firewall_zones import FirewallZones


@runtime_checkable
class UciRoute(Protocol):
    firewall: FirewallWhiteBox
    firewall_zones: FirewallZones


@runtime_checkable
class Tr069Route(Protocol):
    """firewall_zones is intentionally absent — see tr181-path-mapping.md."""
    firewall: Firewall
```

- [ ] **Step 3: Write `impls/uci.py` skeleton.**

Real methods come in Tasks 16–19.

```python
# cpe_plugin/devices/impls/uci.py
"""UCI / fw4 implementations for the RPi prplOS CPE."""

from typing import Any


class UciFirewall:
    def __init__(self, device: Any) -> None:
        self._device = device

    # PacketFilter surface — Task 16
    def add_rule(self, chain, rule, position=None): raise NotImplementedError
    def list_rules(self, chain): raise NotImplementedError
    def get_rule(self, chain, name): raise NotImplementedError
    def remove_rule(self, chain, name): raise NotImplementedError
    def flush_chain(self, chain): raise NotImplementedError
    def set_default_policy(self, chain, policy): raise NotImplementedError
    def get_default_policy(self, chain): raise NotImplementedError
    def get_rule_counters(self, chain, name): raise NotImplementedError

    # Firewall surface (port-forwarding) — Task 17
    def add_port_mapping(self, mapping): raise NotImplementedError
    def list_port_mappings(self): raise NotImplementedError
    def get_port_mapping(self, name): raise NotImplementedError
    def remove_port_mapping(self, name): raise NotImplementedError
    def set_port_mapping_enabled(self, name, enabled): raise NotImplementedError
    def set_dmz_host(self, host): raise NotImplementedError
    def get_dmz_host(self): raise NotImplementedError

    # FirewallWhiteBox additions — implement via `iptables-save` / `nft list ruleset`
    def get_kernel_iptables_dump(self): raise NotImplementedError
    def get_nftables_ruleset(self): raise NotImplementedError


class UciFirewallZones:
    def __init__(self, device): self._device = device
    # Methods filled in Task 19, only if the capability probe confirmed
    # firewall_zones is in scope for v1.
```

- [ ] **Step 4: Write `impls/tr069.py` skeleton.**

```python
# cpe_plugin/devices/impls/tr069.py
"""TR-069 / CWMP implementations for the RPi prplOS CPE.

Each method maps to TR-181 paths per docs/tr181-path-mapping.md. All
RPCs are dispatched through self._device._acs.tr069_server (the GenieACS NBI).
"""

from typing import Any


class Tr069Firewall:
    def __init__(self, device: Any) -> None:
        self._device = device

    # Bodies in Tasks 22–23 — gated on the path mapping.
    def add_rule(self, chain, rule, position=None): raise NotImplementedError
    def list_rules(self, chain): raise NotImplementedError
    def get_rule(self, chain, name): raise NotImplementedError
    def remove_rule(self, chain, name): raise NotImplementedError
    def flush_chain(self, chain): raise NotImplementedError
    def set_default_policy(self, chain, policy): raise NotImplementedError
    def get_default_policy(self, chain): raise NotImplementedError
    def get_rule_counters(self, chain, name): raise NotImplementedError
    def add_port_mapping(self, mapping): raise NotImplementedError
    def list_port_mappings(self): raise NotImplementedError
    def get_port_mapping(self, name): raise NotImplementedError
    def remove_port_mapping(self, name): raise NotImplementedError
    def set_port_mapping_enabled(self, name, enabled): raise NotImplementedError
    def set_dmz_host(self, host): raise NotImplementedError
    def get_dmz_host(self): raise NotImplementedError
```

- [ ] **Step 5: Write `rpi_prplos_cpe.py`.**

```python
# cpe_plugin/devices/rpi_prplos_cpe.py
"""Driver for the Raspberry Pi running prplOS.

Structurally satisfies testprotocols.devices.cpe.CpeDevice. Exposes two
routes (uci, tr069); device-root capabilities alias the default route
(uci). See docs/superpowers/specs/<spec>.md for the design rationale.

Wi-Fi capabilities are out of scope for v1 — attached as _NotImplementedStub
instances that satisfy isinstance checks at registration time and raise
NotImplementedError on first method call.
"""

from __future__ import annotations

import logging
from argparse import Namespace
from typing import ClassVar

from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.libraries.vitro_pexpect import VitroPexpect

from . import _linux_iface as _iface
from ._connect import close_console, open_console
from .impls.tr069 import Tr069Firewall
from .impls.uci import UciFirewall, UciFirewallZones

logger = logging.getLogger(__name__)


class _NotImplementedStub:
    """Attribute-presence stub for archetype satisfaction.

    Used for CpeDevice capabilities (Wi-Fi etc.) that are out of v1 scope.
    isinstance(self, <Protocol>) succeeds because the type checker treats
    every method as present; runtime calls raise NotImplementedError
    pointing at the missing capability by name.
    """

    def __init__(self, capability_name: str) -> None:
        self._capability_name = capability_name

    def __getattr__(self, item: str):
        raise NotImplementedError(
            f"{self._capability_name}.{item} not implemented in cpe-gateway example"
        )


class _UciImpls:
    def __init__(self, device):
        self.firewall = UciFirewall(device)
        self.firewall_zones = UciFirewallZones(device)


class _Tr069Impls:
    def __init__(self, device):
        self.firewall = Tr069Firewall(device)
        # firewall_zones intentionally omitted unless docs/tr181-path-mapping.md
        # marks it Present.


class RpiPrplosCpe(VitroDevice):
    device_type: ClassVar[str]   = "linux_cpe"
    routes: ClassVar[tuple[str, ...]] = ("uci", "tr069")
    default_route: ClassVar[str] = "uci"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._console: VitroPexpect | None = None
        self._cwmp_id: str = config["cwmp_device_id"]
        self._acs = None  # filled in vitro_device_boot

        self.uci   = _UciImpls(self)
        self.tr069 = _Tr069Impls(self)

        # Default-route alias.
        default = getattr(self, self.default_route)
        self.firewall       = default.firewall
        self.firewall_zones = default.firewall_zones

        # Stubs for CpeDevice attrs not implemented in v1.
        self.tr069_client       = _NotImplementedStub("tr069_client")
        self.device_management  = _NotImplementedStub("device_management")
        self.device_lifecycle   = _NotImplementedStub("device_lifecycle")
        self.hw_console         = _NotImplementedStub("hw_console")
        self.wifi_radio         = _NotImplementedStub("wifi_radio")
        self.wifi_bss           = _NotImplementedStub("wifi_bss")
        self.wifi_stations      = _NotImplementedStub("wifi_stations")
        self.wifi_rf            = _NotImplementedStub("wifi_rf")
        self.wifi_transitions   = _NotImplementedStub("wifi_transitions")
        self.wifi_onboarding    = _NotImplementedStub("wifi_onboarding")
        self.ip_interface       = _NotImplementedStub("ip_interface")
        self.ip_routing         = _NotImplementedStub("ip_routing")
        self.nat                = _NotImplementedStub("nat")
        self.conntrack          = _NotImplementedStub("conntrack")
        self.ntp_client         = _NotImplementedStub("ntp_client")

    @hookimpl
    def vitro_device_boot(self, config, cmdline_args, device_manager) -> None:
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        # Resolve and cache the ACS driver — Tr069Route methods need it.
        from testprotocols.devices.infra import AcsDevice
        self._acs = device_manager.get_device_by_type(AcsDevice)
        logger.info("%s booted", self.device_name)

    @hookimpl
    def vitro_device_configure(self, config, cmdline_args, device_manager) -> None:
        logger.info("%s configure (noop)", self.device_name)

    def close(self) -> None:
        close_console(self._console)
        self._console = None

    def execute_command(self, cmd: str, timeout: int = -1) -> str:
        if self._console is None:
            raise RuntimeError(f"{self.device_name}: not connected")
        return self._console.execute_command(cmd, timeout=timeout)
```

- [ ] **Step 6: Run the test — expect PASS.**

```bash
pytest test_suites/pytest_fw/unit/test_rpi_prplos_cpe.py -v
```

If the `isinstance(driver, CpeDevice)` check fails, identify which attribute the Protocol's `__instancecheck__` flagged as missing and add a matching `_NotImplementedStub` line.

- [ ] **Step 7: Commit.**

```bash
git add examples/cpe-gateway/vitro_plugins examples/cpe-gateway/test_suites/pytest_fw/unit
git commit -m "feat(cpe-gateway): RpiPrplosCpe skeleton + plugin-local route Protocols"
```

## Task 16: UciFirewall — rule administration

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/uci.py`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_uci_impls.py`

Methods: `add_rule`, `list_rules`, `get_rule`, `remove_rule`, `flush_chain`, `set_default_policy`, `get_default_policy`. Each issues UCI commands over the device console through `device.execute_command` and parses the response.

UCI command pattern reminder:

```
# Add a rule
uci add firewall rule
uci set firewall.@rule[-1].name='block-foo'
uci set firewall.@rule[-1].src='wan'
uci set firewall.@rule[-1].src_ip='10.0.0.5/32'
uci set firewall.@rule[-1].target='DROP'
uci commit firewall
fw4 reload

# List / inspect
uci show firewall

# Set default policy
uci set firewall.@defaults[0].input='DROP'; uci commit firewall; fw4 reload
```

- [ ] **Step 1: Write the failing tests.**

```python
# test_suites/pytest_fw/unit/test_uci_impls.py
from unittest.mock import MagicMock

from testprotocols.models.firewall import FirewallRule


def _rule(**kw):
    """Build a FirewallRule with sensible defaults so tests stay terse."""
    base = dict(
        name="r",
        action="deny",
        protocol="tcp",
        src_cidr="0.0.0.0/0",
        dst_cidr="0.0.0.0/0",
        dst_port="any",
    )
    base.update(kw)
    return FirewallRule(**base)


def test_add_rule_runs_uci_set_and_reloads_fw4():
    from cpe_plugin.devices.impls.uci import UciFirewall

    device = MagicMock()
    device.execute_command.return_value = ""
    fw = UciFirewall(device)

    fw.add_rule("wan-lan", _rule(name="block-foo", src_cidr="10.0.0.5/32"))

    issued = [c.args[0] for c in device.execute_command.call_args_list]
    assert any(c.startswith("uci add firewall rule") for c in issued)
    assert any("uci set firewall.@rule[-1].name='block-foo'" in c for c in issued)
    assert any("uci commit firewall" in c for c in issued)
    assert any(c == "fw4 reload" or c.endswith("&& fw4 reload") for c in issued)


def test_list_rules_parses_uci_show_output():
    from cpe_plugin.devices.impls.uci import UciFirewall

    device = MagicMock()
    device.execute_command.return_value = (
        "firewall.cfg032=rule\n"
        "firewall.cfg032.name='block-foo'\n"
        "firewall.cfg032.src='wan'\n"
        "firewall.cfg032.src_ip='10.0.0.5/32'\n"
        "firewall.cfg032.target='DROP'\n"
        "firewall.cfg045=rule\n"
        "firewall.cfg045.name='allow-bar'\n"
    )
    fw = UciFirewall(device)
    rules = fw.list_rules("wan-lan")

    names = sorted(r.name for r in rules)
    assert names == ["allow-bar", "block-foo"]


def test_remove_rule_deletes_by_name():
    from cpe_plugin.devices.impls.uci import UciFirewall

    device = MagicMock()
    device.execute_command.side_effect = [
        "firewall.cfg032=rule\nfirewall.cfg032.name='block-foo'\n",  # uci show
        "",  # uci delete
        "",  # uci commit
        "",  # fw4 reload
    ]
    fw = UciFirewall(device)
    fw.remove_rule("wan-lan", "block-foo")

    issued = [c.args[0] for c in device.execute_command.call_args_list]
    assert any("uci delete firewall.cfg032" in c for c in issued)


def test_set_default_policy_writes_defaults_section():
    from cpe_plugin.devices.impls.uci import UciFirewall

    device = MagicMock()
    device.execute_command.return_value = ""
    fw = UciFirewall(device)
    fw.set_default_policy("input", "DROP")

    issued = [c.args[0] for c in device.execute_command.call_args_list]
    assert any("uci set firewall.@defaults[0].input='DROP'" in c for c in issued)


def test_get_default_policy_reads_defaults_section():
    from cpe_plugin.devices.impls.uci import UciFirewall

    device = MagicMock()
    device.execute_command.return_value = "DROP\n"
    fw = UciFirewall(device)
    assert fw.get_default_policy("input") == "DROP"
```

- [ ] **Step 2: Run — expect failures.**

```bash
pytest test_suites/pytest_fw/unit/test_uci_impls.py -v
```

- [ ] **Step 3: Implement the methods.**

```python
# In impls/uci.py — replace the relevant stubs.
import re

from testprotocols.models.firewall import FirewallRule

# Chain name → uci src/dest values. Adjust to match the prplOS default
# zone names confirmed in the capability probe.
_CHAIN_SRC_DEST = {
    "wan-lan": ("wan", "lan"),
    "lan-wan": ("lan", "wan"),
}

_ACTION_MAP = {"allow": "ACCEPT", "deny": "DROP", "reject": "REJECT", "log": "LOG"}


class UciFirewall:
    def __init__(self, device):
        self._device = device

    def _exec(self, cmd: str) -> str:
        return self._device.execute_command(cmd)

    def _commit_and_reload(self) -> None:
        self._exec("uci commit firewall")
        self._exec("fw4 reload")

    def add_rule(self, chain, rule: FirewallRule, position=None) -> None:
        src, dest = _CHAIN_SRC_DEST.get(chain, (chain, ""))
        target = _ACTION_MAP.get(rule.action, rule.action.upper())
        self._exec("uci add firewall rule")
        self._exec(f"uci set firewall.@rule[-1].name='{rule.name}'")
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

    def list_rules(self, chain):
        out = self._exec("uci show firewall")
        section_re = re.compile(r"^firewall\.(\w+)=rule$", re.MULTILINE)
        attrs_re   = re.compile(r"^firewall\.(\w+)\.(\w+)='([^']*)'$", re.MULTILINE)
        sections = section_re.findall(out)
        attrs    = {(s, k): v for s, k, v in attrs_re.findall(out)}

        # Reverse the action map for parsing.
        inv_action = {v: k for k, v in _ACTION_MAP.items()}

        return [
            FirewallRule(
                name=attrs.get((s, "name"), ""),
                action=inv_action.get(attrs.get((s, "target"), ""), "deny"),
                protocol=attrs.get((s, "proto"), "any"),
                src_cidr=attrs.get((s, "src_ip"), "0.0.0.0/0"),
                dst_cidr=attrs.get((s, "dest_ip"), "0.0.0.0/0"),
                dst_port=attrs.get((s, "dest_port"), "any"),
            )
            for s in sections
        ]

    def get_rule(self, chain, name):
        for r in self.list_rules(chain):
            if r.name == name:
                return r
        raise KeyError(name)

    def remove_rule(self, chain, name):
        out = self._exec("uci show firewall")
        m = re.search(rf"^firewall\.(\w+)\.name='{re.escape(name)}'$", out, re.MULTILINE)
        if not m:
            raise KeyError(name)
        section = m.group(1)
        self._exec(f"uci delete firewall.{section}")
        self._commit_and_reload()

    def flush_chain(self, chain):
        for rule in self.list_rules(chain):
            if rule.name:
                self.remove_rule(chain, rule.name)

    def set_default_policy(self, chain, policy):
        self._exec(f"uci set firewall.@defaults[0].{chain}='{policy}'")
        self._commit_and_reload()

    def get_default_policy(self, chain):
        return self._exec(f"uci get firewall.@defaults[0].{chain}").strip()

    def get_rule_counters(self, chain, name):
        raise NotImplementedError("counters not exercised in v1")
```

- [ ] **Step 4: Run — expect PASS.**

```bash
pytest test_suites/pytest_fw/unit/test_uci_impls.py -v \
  -k "add_rule or list_rules or remove_rule or default_policy"
```

- [ ] **Step 5: Commit.**

```bash
git commit -am "feat(cpe-gateway): UciFirewall rule administration"
```

## Task 17: UciFirewall — port mappings

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/uci.py`
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_uci_impls.py`

Methods: `add_port_mapping`, `list_port_mappings`, `get_port_mapping`, `remove_port_mapping`, `set_port_mapping_enabled`, `set_dmz_host`, `get_dmz_host`.

UCI section name for port forwards is `redirect`:

```
uci add firewall redirect
uci set firewall.@redirect[-1].name='lan_http'
uci set firewall.@redirect[-1].src='wan'
uci set firewall.@redirect[-1].src_dport='80'
uci set firewall.@redirect[-1].dest='lan'
uci set firewall.@redirect[-1].dest_ip='192.168.100.50'
uci set firewall.@redirect[-1].dest_port='80'
uci set firewall.@redirect[-1].proto='tcp'
uci commit firewall && fw4 reload
```

- [ ] **Step 1: Write tests for `add_port_mapping` + `list_port_mappings` + `remove_port_mapping` + `set_port_mapping_enabled`.**

Mirror Task 16's pattern. Example detail test:

```python
def test_add_port_mapping_runs_uci_redirect():
    from cpe_plugin.devices.impls.uci import UciFirewall
    from testprotocols.models.firewall import PortMapping

    device = MagicMock()
    device.execute_command.return_value = ""
    fw = UciFirewall(device)

    fw.add_port_mapping(PortMapping(
        name="lan_http",
        external_port=80,
        protocol="tcp",
        internal_host="192.168.100.50",
        internal_port=80,
    ))

    issued = [c.args[0] for c in device.execute_command.call_args_list]
    assert any("uci add firewall redirect" in c for c in issued)
    assert any("name='lan_http'" in c for c in issued)
    assert any("src_dport='80'" in c for c in issued)
    assert any("dest_ip='192.168.100.50'" in c for c in issued)
    assert any("dest_port='80'" in c for c in issued)
    assert any("proto='tcp'" in c for c in issued)
```

Write similar tests for `list_port_mappings`, `remove_port_mapping`, `set_port_mapping_enabled`.

- [ ] **Step 2: Run — expect failures.**

- [ ] **Step 3: Implement the methods.**

Pattern mirrors Task 16. `list_port_mappings` parses `uci show firewall` filtering on `=redirect` sections and rebuilds `PortMapping` from `src_dport`, `dest_ip`, `dest_port`, `proto`, `name`. `set_port_mapping_enabled` toggles `.enabled='1'` / `'0'`. `set_dmz_host` writes to whichever UCI key the probe identified (or `raise NotImplementedError` with a clear message if there's no DMZ-host equivalent on prplOS).

- [ ] **Step 4: Run — expect PASS.**

- [ ] **Step 5: Commit.**

```bash
git commit -am "feat(cpe-gateway): UciFirewall port mappings"
```

## Task 18: UciFirewall — counters

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/uci.py`
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_uci_impls.py`

- [ ] **Step 1: Decide.**

Counters are not in v1 scope. **Skip this task** — the `raise NotImplementedError("counters not exercised in v1")` stub from Task 16 stands. If a future UC needs them, implement via `iptables-save -c` parsing.

## Task 19: UciFirewallZones — conditional

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/uci.py`
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_uci_impls.py`

UC-CPE-FW-01 may want to read back the *zone-default* deny policy because that's how prplOS expresses LAN/WAN policy. Implement `UciFirewallZones` only if the capability probe found `firewall_zones`-like UCI sections AND UC-CPE-FW-01 will use them.

- [ ] **Step 1: Decide based on probe artefacts.**

If `firewall_zones` is in scope for v1: implement `list_zones`, `get_zone`, `set_zone_defaults`, `set_forwarding`, `list_forwarding` against UCI `zone` / `forwarding` sections. Test pattern is identical to Task 16/17. The full Protocol is in `testprotocols/packages/testprotocols/src/testprotocols/firewall_zones.py`.

If not in scope: leave the `raise NotImplementedError` stub. UC-CPE-FW-01 then reads `set_default_policy` / `get_default_policy` on the global `firewall.@defaults[0]` only.

- [ ] **Step 2: Implement, test, commit (only if in scope).**

```bash
git commit -am "feat(cpe-gateway): UciFirewallZones for zone-based defaults"
```

## Task 20: Default-route alias regression test

**Files:**
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_rpi_prplos_cpe.py`

- [ ] **Step 1: Add the regression test.**

```python
def test_default_route_alias_points_at_uci_route():
    from argparse import Namespace
    from cpe_plugin.devices.rpi_prplos_cpe import RpiPrplosCpe

    config = {
        "name": "cpe",
        "connection_type": "serial",
        "port": "/dev/ttyUSB0",
        "baudrate": 115200,
        "username": "root",
        "password": "",
        "cwmp_device_id": "00256D-RPi4-CPE0001",
    }
    driver = RpiPrplosCpe.__new__(RpiPrplosCpe)
    RpiPrplosCpe.__init__(driver, config, Namespace(save_console_logs=""))

    # Identity check — device.firewall MUST be the same object as device.uci.firewall.
    assert driver.firewall is driver.uci.firewall
    assert driver.firewall_zones is driver.uci.firewall_zones
```

- [ ] **Step 2: Run — expect PASS** (Task 15's `__init__` already establishes the alias).

- [ ] **Step 3: Commit.**

```bash
git commit -am "test(cpe-gateway): default-route alias regression"
```

---

# Phase 4 — CPE driver: TR-069 route

`Tr069Firewall` implements the same `Firewall` Protocol over the GenieACS NBI. TR-181 paths come from `docs/tr181-path-mapping.md` (Task 4). Methods without TR-181 backing keep `raise NotImplementedError("no TR-181 backing on this prplOS image")` — or are omitted from `_Tr069Impls` entirely so callers get `AttributeError` at lookup time. The decision is per-method based on the path-mapping doc.

## Task 21: Tr069Firewall structural-satisfaction sanity check

**Files:**
- Create: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_tr069_impls.py`

- [ ] **Step 1: Write the structural test.**

```python
# test_suites/pytest_fw/unit/test_tr069_impls.py
from unittest.mock import MagicMock

from testprotocols.firewall import Firewall


def test_tr069_route_firewall_satisfies_firewall_protocol():
    from cpe_plugin.devices.impls.tr069 import Tr069Firewall

    fw = Tr069Firewall(device=MagicMock(_acs=MagicMock(), _cwmp_id="CPE-1"))
    assert isinstance(fw, Firewall), (
        "Tr069Firewall must satisfy the Firewall protocol surface"
    )
```

- [ ] **Step 2: Run — expect FAIL if any required method is missing.**

- [ ] **Step 3: Fix the stub method list in `impls/tr069.py`** until every `Firewall` (which extends `PacketFilter`) method has at least a stub. Methods absent from `tr181-path-mapping.md` keep `raise NotImplementedError`.

- [ ] **Step 4: Run — expect PASS.**

- [ ] **Step 5: Commit.**

```bash
git commit -am "test(cpe-gateway): Tr069Firewall stub satisfies Firewall protocol"
```

## Task 22: Tr069Firewall — rule administration

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/tr069.py`
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_tr069_impls.py`

Methods: `add_rule`, `list_rules`, `get_rule`, `remove_rule`, `set_default_policy`, `get_default_policy`. The exact TR-181 paths are read from `docs/tr181-path-mapping.md`. Below assumes the canonical paths `Device.Firewall.Chain.{i}.Rule.{i}` are present.

- [ ] **Step 1: Write the failing tests using a mocked `Tr069Server`.**

```python
from unittest.mock import MagicMock


def test_add_rule_calls_AddObject_then_SPV():
    from cpe_plugin.devices.impls.tr069 import Tr069Firewall
    from testprotocols.models.firewall import FirewallRule

    acs = MagicMock()
    acs.tr069_server.AddObject.return_value = [{"instance": "Device.Firewall.Chain.1.Rule.5."}]
    device = MagicMock(_acs=acs, _cwmp_id="CPE-1")
    fw = Tr069Firewall(device)

    fw.add_rule(
        "wan-lan",
        FirewallRule(
            name="block-foo",
            action="deny",
            protocol="tcp",
            src_cidr="10.0.0.5/32",
            dst_cidr="0.0.0.0/0",
            dst_port="any",
        ),
    )

    acs.tr069_server.AddObject.assert_called_once_with(
        "Device.Firewall.Chain.1.Rule.", cpe_id="CPE-1",
    )
    spv_call = acs.tr069_server.SPV.call_args
    params = spv_call.args[0] if spv_call.args else spv_call.kwargs["param_value"]
    names = {p["name"] for p in params}
    assert "Device.Firewall.Chain.1.Rule.5.SourceIP" in names
    assert "Device.Firewall.Chain.1.Rule.5.Target" in names


def test_list_rules_GPNs_chain_then_GPVs_each():
    from cpe_plugin.devices.impls.tr069 import Tr069Firewall

    acs = MagicMock()
    acs.tr069_server.GPN.return_value = [
        {"parameterName": "Device.Firewall.Chain.1.Rule.5."},
        {"parameterName": "Device.Firewall.Chain.1.Rule.6."},
    ]
    acs.tr069_server.GPV.return_value = [
        {"Device.Firewall.Chain.1.Rule.5.SourceIP":   "10.0.0.5/32"},
        {"Device.Firewall.Chain.1.Rule.5.Target":     "Drop"},
        {"Device.Firewall.Chain.1.Rule.5.Description": "block-foo"},
        {"Device.Firewall.Chain.1.Rule.6.SourceIP":   "10.0.0.6/32"},
        {"Device.Firewall.Chain.1.Rule.6.Target":     "Drop"},
        {"Device.Firewall.Chain.1.Rule.6.Description": "block-bar"},
    ]
    device = MagicMock(_acs=acs, _cwmp_id="CPE-1")
    fw = Tr069Firewall(device)

    rules = fw.list_rules("wan-lan")
    assert sorted(r.name for r in rules) == ["block-bar", "block-foo"]
```

(Adjust TR-181 field names to whatever `tr181-path-mapping.md` resolved.)

- [ ] **Step 2: Run — expect failures.**

- [ ] **Step 3: Implement.**

```python
# In impls/tr069.py
from testprotocols.models.firewall import FirewallRule

FW_CHAIN_ROOT = "Device.Firewall.Chain.{chain}."
FW_RULE_ROOT  = FW_CHAIN_ROOT + "Rule."

# Chain-name → TR-181 chain index. Resolve from the capability probe.
CHAIN_INDEX = {
    "wan-lan": 1,
    "lan-wan": 2,
}

_TR181_ACTION = {"allow": "Accept", "deny": "Drop", "reject": "Reject"}
_INV_ACTION   = {v: k for k, v in _TR181_ACTION.items()}


def _flatten(rows):
    """Collapse a GenieACS GPV list[dict[name,value]] into one dict."""
    out = {}
    for row in rows:
        out.update(row)
    return out


class Tr069Firewall:
    def __init__(self, device):
        self._device = device

    @property
    def _server(self):
        return self._device._acs.tr069_server

    @property
    def _cpe_id(self):
        return self._device._cwmp_id

    def add_rule(self, chain, rule: FirewallRule, position=None):
        root = FW_RULE_ROOT.format(chain=CHAIN_INDEX[chain])
        added = self._server.AddObject(root, cpe_id=self._cpe_id)
        instance = added[0]["instance"]  # e.g. "Device.Firewall.Chain.1.Rule.5."
        params = []
        if rule.src_cidr and rule.src_cidr != "0.0.0.0/0":
            params.append({"name": instance + "SourceIP", "value": rule.src_cidr, "type": "xsd:string"})
        if rule.dst_cidr and rule.dst_cidr != "0.0.0.0/0":
            params.append({"name": instance + "DestIP", "value": rule.dst_cidr, "type": "xsd:string"})
        target = _TR181_ACTION.get(rule.action, rule.action.title())
        params.append({"name": instance + "Target", "value": target, "type": "xsd:string"})
        if rule.name:
            params.append({"name": instance + "Description", "value": rule.name, "type": "xsd:string"})
        self._server.SPV(params, cpe_id=self._cpe_id)

    def list_rules(self, chain):
        root = FW_RULE_ROOT.format(chain=CHAIN_INDEX[chain])
        instances = [
            row.get("parameterName") or next(iter(row.values()))
            for row in self._server.GPN(root, True, cpe_id=self._cpe_id)
        ]
        fields = []
        for inst in instances:
            for f in ("SourceIP", "DestIP", "Target", "Description"):
                fields.append(inst + f)
        values = _flatten(self._server.GPV(fields, cpe_id=self._cpe_id))
        return [
            FirewallRule(
                name=values.get(inst + "Description") or "",
                action=_INV_ACTION.get(values.get(inst + "Target", ""), "deny"),
                protocol="any",
                src_cidr=values.get(inst + "SourceIP") or "0.0.0.0/0",
                dst_cidr=values.get(inst + "DestIP")   or "0.0.0.0/0",
                dst_port="any",
            )
            for inst in instances
        ]

    def get_rule(self, chain, name):
        for r in self.list_rules(chain):
            if r.name == name:
                return r
        raise KeyError(name)

    def remove_rule(self, chain, name):
        root = FW_RULE_ROOT.format(chain=CHAIN_INDEX[chain])
        instances = [
            row.get("parameterName") or next(iter(row.values()))
            for row in self._server.GPN(root, True, cpe_id=self._cpe_id)
        ]
        for inst in instances:
            desc_rows = self._server.GPV([inst + "Description"], cpe_id=self._cpe_id)
            if _flatten(desc_rows).get(inst + "Description") == name:
                self._server.DelObject(inst, cpe_id=self._cpe_id)
                return
        raise KeyError(name)

    def set_default_policy(self, chain, policy):
        path = FW_CHAIN_ROOT.format(chain=CHAIN_INDEX[chain]) + "DefaultAction"
        self._server.SPV(
            [{"name": path, "value": policy, "type": "xsd:string"}],
            cpe_id=self._cpe_id,
        )

    def get_default_policy(self, chain):
        path = FW_CHAIN_ROOT.format(chain=CHAIN_INDEX[chain]) + "DefaultAction"
        return _flatten(self._server.GPV([path], cpe_id=self._cpe_id)).get(path)
```

- [ ] **Step 4: Run — expect PASS.**

- [ ] **Step 5: Commit.**

```bash
git commit -am "feat(cpe-gateway): Tr069Firewall rule administration (TR-181 backed)"
```

## Task 23: Tr069Firewall — port mappings

**Files:**
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/impls/tr069.py`
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_tr069_impls.py`

Methods: `add_port_mapping`, `list_port_mappings`, `get_port_mapping`, `remove_port_mapping`, `set_port_mapping_enabled`. Use the path from `tr181-path-mapping.md` — either `Device.NAT.PortMapping.{i}` or `Device.Firewall.Chain.{i}.Rule.{i}` with `Target=Forward`.

- [ ] **Step 1: Write failing tests.**

Mirror Task 22's patterns, swapping `FirewallRule` for `PortMapping`. Assert the chosen TR-181 path is used.

- [ ] **Step 2: Implement.**

Use the path constant from `tr181-path-mapping.md`. If the path is `Device.NAT.PortMapping.{i}`, the SPV field set maps `PortMapping` fields to TR-181 leaves like `.ExternalPort`, `.InternalClient`, `.InternalPort`, `.Protocol`, `.Description`, `.Enable`. If using `Device.Firewall.Chain.{i}.Rule.{i}.Target=Forward`, the field set is different — follow the mapping doc strictly.

- [ ] **Step 3: Run — expect PASS.**

- [ ] **Step 4: Commit.**

```bash
git commit -am "feat(cpe-gateway): Tr069Firewall port mappings"
```

---

# Phase 5 — Supporting drivers (router / WAN / LAN / provisioner)

Reuse from sibling examples (`sip-telephony`, `sdwan-digital-twin`) if compatible; otherwise write minimal new drivers. Existing helpers (`_connect.py`, `_linux_iface.py`) already cover the substrate-level shell-out pattern used by every Linux container in the testbed.

## Task 24: Inspect sibling plugins; decide reuse strategy

**Files:**
- Modify: `examples/cpe-gateway/docs/image-versions.md` (add a "Supporting drivers" section)

- [ ] **Step 1: Audit sibling plugins.**

```bash
ls -R examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/
ls -R examples/sdwan-digital-twin/vitro_plugins/sdwan/sdwan_plugin/devices/
grep -rE "device_type *= *['\"]linux_(router|wan_server|lan_client|provisioner)" \
  examples/sip-telephony/vitro_plugins/ examples/sdwan-digital-twin/vitro_plugins/
```

For each match, read the driver and decide: import unchanged, copy + tweak, or write fresh.

- [ ] **Step 2: Record the decision.**

Append to `docs/image-versions.md`:

```markdown
## Supporting drivers — reuse decisions

| device_type | Source | Reuse strategy | Notes |
| --- | --- | --- | --- |
| `linux_router` | <example>/<file> | Import as-is / Copy + tweak / Fresh | rationale |
| `linux_wan_server` | ... | ... | ... |
| `linux_lan_client` | ... | ... | ... |
| `linux_provisioner` | ... | ... | ... |
```

- [ ] **Step 3: Commit.**

```bash
git add examples/cpe-gateway/docs/image-versions.md
git commit -m "docs(cpe-gateway): supporting-driver reuse decisions"
```

## Task 25: Wire supporting drivers

**Files:**
- Create or copy as decided in Task 24:
  - `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/frr_router.py`
  - `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/wan_server.py`
  - `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/lan_client.py`
  - `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/devices/isc_dhcp_provisioner.py`
- Modify: `examples/cpe-gateway/vitro_plugins/cpe/cpe_plugin/__init__.py` — extend the `vitro_add_devices` dict with the additional classes

- [ ] **Step 1: For each reused driver, copy or import.**

If forking: `cp` from the source example, then `sed`-rename `from sip_plugin...` → `from cpe_plugin...` imports.

If importing as-is: from `cpe_plugin/__init__.py`, do `from sip_plugin.devices.frr_router import FrrRouter` and include it in the `vitro_add_devices` return dict. (Requires `vitro-sip` to be installed in the cpe venv — add to `pyproject.toml` dependencies if needed.)

Updated `cpe_plugin/__init__.py`:

```python
from vitro import hookimpl

from cpe_plugin.devices.frr_router import FrrRouter
from cpe_plugin.devices.genieacs_acs import GenieacsAcs
from cpe_plugin.devices.isc_dhcp_provisioner import IscDhcpProvisioner
from cpe_plugin.devices.lan_client import LanClient
from cpe_plugin.devices.rpi_prplos_cpe import RpiPrplosCpe
from cpe_plugin.devices.wan_server import WanServer


@hookimpl
def vitro_add_devices():
    return {
        "linux_cpe":          RpiPrplosCpe,
        "linux_acs":          GenieacsAcs,
        "linux_router":       FrrRouter,
        "linux_wan_server":   WanServer,
        "linux_lan_client":   LanClient,
        "linux_provisioner":  IscDhcpProvisioner,
    }
```

- [ ] **Step 2: Smoke-test plugin discovery.**

```bash
python -c "from vitro import plugin_manager as pm; print({k for d in pm.hook.vitro_add_devices() for k in d})"
```

Expected: set includes `linux_cpe`, `linux_acs`, `linux_router`, `linux_wan_server`, `linux_lan_client`, `linux_provisioner`.

- [ ] **Step 3: Commit.**

```bash
git commit -am "feat(cpe-gateway): wire supporting drivers (router/wan/lan/provisioner)"
```

---

# Phase 6 — testoperations function (separate repo)

This task lives in the **`testprotocols` repo**, not vitro-bdd. Switch repo working directory at the start.

## Task 26: `reboot_via_tr069_and_observe_recovery`

**Files (in the `testprotocols` repo):**
- Modify: `packages/testoperations/src/testoperations/tr069_server.py`
- Modify: `packages/testoperations/tests/test_tr069_server.py`

- [ ] **Step 1: Switch to the testprotocols repo and venv.**

```bash
cd /home/rjvisser/projects/req-tst/testprotocols
source .venv-3.12/bin/activate
```

- [ ] **Step 2: Write the failing test.**

```python
# packages/testoperations/tests/test_tr069_server.py
from unittest.mock import MagicMock

import pytest


def test_reboot_via_tr069_and_observe_recovery_returns_timing():
    from testoperations.tr069_server import (
        reboot_via_tr069_and_observe_recovery,
        RecoveryResult,
    )

    tr069 = MagicMock()
    lifecycle = MagicMock()
    mgmt = MagicMock()

    # Simulate: offline, offline, then online — recovers on the third poll.
    mgmt.is_online.side_effect = [False, False, True]

    result = reboot_via_tr069_and_observe_recovery(
        tr069_server=tr069,
        target_lifecycle=lifecycle,
        target_management=mgmt,
        target_id="CPE-1",
        timeout=10.0,
        poll_interval=0.01,  # keep the test fast
    )

    tr069.Reboot.assert_called_once_with(cpe_id="CPE-1")
    assert isinstance(result, RecoveryResult)
    assert result.online_at >= result.issued_at
    assert result.recovery_seconds == pytest.approx(
        result.online_at - result.issued_at, abs=1e-6
    )


def test_reboot_via_tr069_raises_timeout_when_device_does_not_return():
    from testoperations.tr069_server import reboot_via_tr069_and_observe_recovery

    tr069 = MagicMock()
    lifecycle = MagicMock()
    mgmt = MagicMock()
    mgmt.is_online.return_value = False

    with pytest.raises(TimeoutError):
        reboot_via_tr069_and_observe_recovery(
            tr069_server=tr069,
            target_lifecycle=lifecycle,
            target_management=mgmt,
            target_id="CPE-1",
            timeout=0.2,
            poll_interval=0.05,
        )
```

- [ ] **Step 3: Run — expect failures.**

```bash
pytest packages/testoperations/tests/test_tr069_server.py -v
```

- [ ] **Step 4: Implement the operation.**

```python
# packages/testoperations/src/testoperations/tr069_server.py
"""ACS-orchestrated operations (TR-069 / CWMP)."""

from __future__ import annotations

import time
from dataclasses import dataclass

from testprotocols.device_lifecycle import DeviceLifecycle
from testprotocols.device_management import DeviceManagement
from testprotocols.tr069_server import Tr069Server


@dataclass
class RecoveryResult:
    issued_at: float
    offline_at: float | None
    online_at: float
    recovery_seconds: float


def reboot_via_tr069_and_observe_recovery(
    tr069_server: Tr069Server,
    target_lifecycle: DeviceLifecycle,
    target_management: DeviceManagement,
    target_id: str,
    timeout: float = 120.0,
    poll_interval: float = 1.0,
) -> RecoveryResult:
    """Trigger a TR-069 Reboot RPC and observe the managed device's return.

    Returns timing facts; assertion on SLOs is the caller's job.

    Raises TimeoutError if the device does not return within ``timeout``.
    """
    issued_at = time.monotonic()
    tr069_server.Reboot(cpe_id=target_id)

    offline_at: float | None = None
    deadline = issued_at + timeout
    while time.monotonic() < deadline:
        online = target_management.is_online()
        now = time.monotonic()
        if online:
            if offline_at is not None or now > issued_at + poll_interval:
                return RecoveryResult(
                    issued_at=issued_at,
                    offline_at=offline_at,
                    online_at=now,
                    recovery_seconds=now - issued_at,
                )
        else:
            if offline_at is None:
                offline_at = now
        time.sleep(poll_interval)
    raise TimeoutError(
        f"Device {target_id} did not recover within {timeout}s"
    )
```

- [ ] **Step 5: Run — expect PASS.**

```bash
pytest packages/testoperations/tests/test_tr069_server.py -v
```

- [ ] **Step 6: Commit.**

```bash
git add packages/testoperations
git commit -m "feat(testoperations): reboot_via_tr069_and_observe_recovery"
```

(Do not push — the vitro-bdd venv installs `testoperations` editable from the local working tree, so the change is already live for downstream tasks.)

- [ ] **Step 7: Switch back to vitro-bdd.**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/cpe-gateway
source .venv-3.12/bin/activate
```

- [ ] **Step 8: Verify the editable install picked up the change.**

```bash
python -c "from testoperations.tr069_server import reboot_via_tr069_and_observe_recovery, RecoveryResult; print(reboot_via_tr069_and_observe_recovery.__doc__.splitlines()[0])"
```

Expected: prints the first docstring line. If `ImportError`, re-run `uv pip install -e ../../../testprotocols/packages/testoperations --force-reinstall`.

---

# Phase 7 — System use cases (L0) + Gherkin features (L1)

Each task in this phase produces one L0 markdown (Cockburn-style) and the matching `.feature` file, then runs `pytest --collect-only` to confirm the feature loads.

UC catalog:

| ID | Title (short) |
| --- | --- |
| UC-CPE-FW-01 | Default WAN→LAN deny posture |
| UC-CPE-FW-02 | Operator opens an inbound port forward |
| UC-CPE-FW-03 | Admin blocks LAN client egress to a destination |
| UC-CPE-FW-04 | Cross-channel parity |
| UC-CPE-FW-05 | Firewall rules persist across reboot |

## Task 27: UC-CPE-FW-01 — default WAN→LAN deny posture

**Files:**
- Create: `examples/cpe-gateway/test_suites/system_use_cases/UC-CPE-FW-01 Default WAN-LAN deny posture.md`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/features/UC-CPE-FW-01 Default WAN-LAN deny posture.feature`

- [ ] **Step 1: Write the L0 markdown.**

Cockburn-style system use case. Required fields: baseline (no operator-added rules) → all WAN-originated probes to LAN time out, LAN→WAN egress unaffected. Traceability section MUST point at the matching `.feature` file and the relevant Protocols / step-def module.

- [ ] **Step 2: Write the feature file.**

```gherkin
# UC-CPE-FW-01 Default WAN-LAN deny posture.feature
Feature: UC-CPE-FW-01 Default WAN-LAN deny posture

  As a CPE deployment baseline
  I want WAN-originated probes to LAN to be denied without any operator rules
  So that LAN hosts are isolated by default while LAN-originated egress works

  Background:
    Given the CPE is in its factory-default firewall state
    And a LAN host runs an HTTP service on port 80

  Scenario: UC-CPE-FW-01-Main: WAN cannot reach LAN HTTP; LAN can reach WAN
    When a WAN client probes the CPE's WAN IP on port 80
    Then the probe times out
    When the LAN host issues an HTTP GET to a WAN server
    Then the WAN server returns 200 OK
```

- [ ] **Step 3: Confirm collection.**

```bash
pytest test_suites/pytest_fw/ --collect-only -k "UC-CPE-FW-01"
```

Expected: one scenario discovered (no implementation yet — step defs land in Phase 8).

- [ ] **Step 4: Commit.**

```bash
git add examples/cpe-gateway/test_suites
git commit -m "docs(cpe-gateway): UC-CPE-FW-01 use case + feature"
```

## Task 28: UC-CPE-FW-02 — operator opens an inbound port forward

**Files:**
- Create: `examples/cpe-gateway/test_suites/system_use_cases/UC-CPE-FW-02 Inbound port forward.md`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/features/UC-CPE-FW-02 Inbound port forward.feature`

- [ ] **Step 1: Write the L0 markdown** — emphasize the *channel* Examples-table dimension (uci vs tr069).

- [ ] **Step 2: Write the feature file.**

```gherkin
Feature: UC-CPE-FW-02 Inbound port forward

  As a CPE operator
  I want to open a port forward from WAN to a LAN host
  So that an external client can reach the LAN service via the CPE's WAN IP

  Background:
    Given the CPE is in its factory-default firewall state
    And a LAN host runs an HTTP service on port 80

  Scenario Outline: UC-CPE-FW-02-Main: <channel> add → reachable → remove → unreachable
    When the operator adds a port forward "lan_http" via <channel>
    Then the rule is observable on the CPE via <channel>
    And a WAN client can reach the LAN service on the CPE's WAN IP
    When the operator removes the port forward "lan_http" via <channel>
    Then a WAN client cannot reach the LAN service

    Examples: channel
      | channel |
      | uci     |
      | tr069   |
```

- [ ] **Step 3: Confirm collection (expect 2 scenarios from the outline).**

- [ ] **Step 4: Commit.**

```bash
git commit -am "docs(cpe-gateway): UC-CPE-FW-02 use case + feature"
```

## Task 29: UC-CPE-FW-03 — admin blocks LAN client egress

**Files:**
- Create: `examples/cpe-gateway/test_suites/system_use_cases/UC-CPE-FW-03 LAN egress block.md`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/features/UC-CPE-FW-03 LAN egress block.feature`

- [ ] **Step 1: L0 markdown** — channel matrix again, admin adds the egress rule via UCI OR TR-069.

- [ ] **Step 2: Feature file.**

```gherkin
Feature: UC-CPE-FW-03 LAN egress block

  As a CPE admin
  I want to block a LAN client's egress to a specific WAN destination
  So that targeted policy is enforceable from either configuration channel

  Background:
    Given the CPE is in its factory-default firewall state
    And the LAN host has connectivity to two WAN destinations: "wan_blocked" and "wan_other"

  Scenario Outline: UC-CPE-FW-03-Main: <channel> egress block is enforced and observable
    When the admin adds an egress deny rule for the LAN host to "wan_blocked" via <channel>
    Then the rule is observable on the CPE via <channel>
    And the LAN host cannot reach "wan_blocked"
    And the LAN host can still reach "wan_other"
    When the admin removes the egress deny rule via <channel>
    Then the LAN host can reach "wan_blocked" again

    Examples: channel
      | channel |
      | uci     |
      | tr069   |
```

- [ ] **Step 3: Confirm collection.**

- [ ] **Step 4: Commit.**

```bash
git commit -am "docs(cpe-gateway): UC-CPE-FW-03 use case + feature"
```

## Task 30: UC-CPE-FW-04 — cross-channel parity

**Files:**
- Create: `examples/cpe-gateway/test_suites/system_use_cases/UC-CPE-FW-04 Cross-channel parity.md`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/features/UC-CPE-FW-04 Cross-channel parity.feature`

- [ ] **Step 1: L0 markdown** — narrative: a rule applied via channel X is observable via channel Y describing the same logical state, and the behaviour probe matches regardless of which channel was used.

- [ ] **Step 2: Feature file.**

```gherkin
Feature: UC-CPE-FW-04 Cross-channel parity

  As a CPE owner
  I want firewall state observed via either channel to describe the same logical rules
  So that operators and admins can collaborate without channel-induced drift

  Background:
    Given the CPE is in its factory-default firewall state

  Scenario: UC-CPE-FW-04-Main-A: TR-069 add → UCI readback shows the same canonical rule
    When the operator adds a port forward "lan_http" via tr069
    Then the rule is observable on the CPE via uci
    And the canonical PortMapping read via uci equals the one applied via tr069

  Scenario: UC-CPE-FW-04-Main-B: UCI add → TR-069 readback shows the same canonical rule
    When the operator adds a port forward "lan_http" via uci
    Then the rule is observable on the CPE via tr069
    And the canonical PortMapping read via tr069 equals the one applied via uci

  Scenario: UC-CPE-FW-04-Behaviour: the behaviour probe matches regardless of channel used
    Given a LAN host runs an HTTP service on port 80
    When the operator adds a port forward "lan_http" via uci
    Then a WAN client can reach the LAN service on the CPE's WAN IP
    When the operator removes the port forward "lan_http" via uci
    Then a WAN client cannot reach the LAN service
    When the operator adds the same port forward via tr069
    Then a WAN client can reach the LAN service on the CPE's WAN IP
```

- [ ] **Step 3: Confirm collection.**

- [ ] **Step 4: Commit.**

```bash
git commit -am "docs(cpe-gateway): UC-CPE-FW-04 use case + feature"
```

## Task 31: UC-CPE-FW-05 — firewall persistence across reboot

**Files:**
- Create: `examples/cpe-gateway/test_suites/system_use_cases/UC-CPE-FW-05 Firewall persistence across reboot.md`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/features/UC-CPE-FW-05 Firewall persistence across reboot.feature`

- [ ] **Step 1: Pick the recovery SLO.**

Choose a numeric ceiling for "recovered within X seconds" based on the RPi prplOS boot duration. Run one warm reboot via TR-069 (use the bare minimum scaffold you have so far — `_post_task` directly) and time it. Pick `<measured> + 50% slack`. Document the chosen value in the L0 markdown's Success Guarantees section. Initial estimate: **120 seconds** is a defensible upper bound for a fresh RPi prplOS image.

- [ ] **Step 2: L0 markdown.**

- [ ] **Step 3: Feature file.**

```gherkin
Feature: UC-CPE-FW-05 Firewall persistence across reboot

  As a CPE operator
  I want operator-added firewall rules to survive a reboot
  So that policy doesn't silently revert after maintenance windows or remote restarts

  Background:
    Given the CPE is in its factory-default firewall state
    And a LAN host runs an HTTP service on port 80

  Scenario: UC-CPE-FW-05-Main: TR-069 reboot preserves operator-added rules
    When the operator adds a port forward "lan_http" via tr069
    Then a WAN client can reach the LAN service on the CPE's WAN IP
    When the operator reboots the CPE via tr069
    Then the CPE returns to service within 120 seconds
    And the rule is observable on the CPE via tr069
    And a WAN client can still reach the LAN service on the CPE's WAN IP
```

- [ ] **Step 4: Confirm collection.**

- [ ] **Step 5: Commit.**

```bash
git commit -am "docs(cpe-gateway): UC-CPE-FW-05 use case + feature"
```

---

# Phase 8 — Step definitions

Step defs are thin wrappers: they call protocol methods on the device (or testoperations functions). No business logic; no assertions in operations.

## Task 32: Route-dispatch helper

**Files:**
- Create: `examples/cpe-gateway/test_suites/pytest_fw/step_defs/_helpers.py`
- Create: `examples/cpe-gateway/test_suites/pytest_fw/unit/test_step_helpers.py`

- [ ] **Step 1: Write the failing test.**

```python
# unit/test_step_helpers.py
from unittest.mock import MagicMock

import pytest


def test_pick_route_returns_route_subnamespace():
    from step_defs._helpers import pick_route

    cpe = MagicMock()
    cpe.uci   = MagicMock(_name="uci-route")
    cpe.tr069 = MagicMock(_name="tr069-route")
    cpe.routes = ("uci", "tr069")

    assert pick_route(cpe, "uci")._name   == "uci-route"
    assert pick_route(cpe, "tr069")._name == "tr069-route"


def test_pick_route_rejects_unknown_channel():
    from step_defs._helpers import pick_route

    cpe = MagicMock()
    cpe.routes = ("uci", "tr069")
    with pytest.raises(ValueError, match="unknown channel"):
        pick_route(cpe, "snmp")
```

- [ ] **Step 2: Implement.**

```python
# step_defs/_helpers.py
"""Step-definition helpers for the cpe-gateway suite."""

from typing import Any


def pick_route(cpe: Any, channel: str) -> Any:
    """Return the route sub-namespace named ``channel`` on the CPE driver.

    Channel names are part of the public feature-file surface. Refuses
    unknown channels so typos fail fast at the step level.
    """
    if channel not in cpe.routes:
        raise ValueError(
            f"unknown channel {channel!r}; expected one of {cpe.routes}"
        )
    return getattr(cpe, channel)
```

- [ ] **Step 3: Run — expect PASS.**

- [ ] **Step 4: Commit.**

```bash
git add examples/cpe-gateway/test_suites
git commit -m "feat(cpe-gateway): route-dispatch step helper"
```

## Task 33: firewall_steps — UC-CPE-FW-01 baseline

**Files:**
- Create: `examples/cpe-gateway/test_suites/pytest_fw/step_defs/firewall_steps.py`

The factory-default state, LAN HTTP service, WAN-probe-times-out, LAN-egress-works steps.

- [ ] **Step 1: Inventory the needed step text.**

| Step | Type | Notes |
| --- | --- | --- |
| `Given the CPE is in its factory-default firewall state` | given | flush operator-added rules; reset port forwards |
| `Given a LAN host runs an HTTP service on port 80` | given | `python3 -m http.server 80` on the LAN container |
| `When a WAN client probes the CPE's WAN IP on port 80` | when | `curl --max-time 5 http://<cpe-wan-ip>:80` from WAN container |
| `Then the probe times out` | then | assert curl exit indicates timeout/refused |
| `When the LAN host issues an HTTP GET to a WAN server` | when | curl from LAN to WAN host |
| `Then the WAN server returns 200 OK` | then | parse curl response code |

- [ ] **Step 2: Write the step defs.**

```python
# step_defs/firewall_steps.py
"""Step definitions for the firewall feature files (UC-CPE-FW-01..04)."""

from pytest_bdd import given, parsers, then, when

from testprotocols.devices.cpe import CpeDevice
from testprotocols.firewall import Firewall
from testprotocols.models.firewall import FirewallRule, PortMapping

from ._helpers import pick_route


# --- Background helpers --------------------------------------------------

@given("the CPE is in its factory-default firewall state")
def cpe_factory_default(device_manager, bf_context):
    cpe = device_manager.get_device_by_type(CpeDevice)
    # Flush every operator-added rule on the default route, in both directions.
    for chain in ("wan-lan", "lan-wan"):
        for rule in cpe.firewall.list_rules(chain):
            if rule.name:
                cpe.firewall.remove_rule(chain, rule.name)
    for mapping in cpe.firewall.list_port_mappings():
        if mapping.name:
            cpe.firewall.remove_port_mapping(mapping.name)
    bf_context.cpe = cpe


@given("a LAN host runs an HTTP service on port 80")
def lan_http_service(device_manager, bf_context):
    lan = device_manager.get_device_by_name("lan")
    lan.execute_command("pkill -f 'http.server 80' || true")
    lan.execute_command("nohup python3 -m http.server 80 >/tmp/http.log 2>&1 &")
    bf_context.lan = lan
    bf_context.lan_host_ip = lan.execute_command(
        "ip -4 -o addr show | awk '{print $4}' | head -1"
    ).split("/")[0]


# --- Probes --------------------------------------------------------------

@when("a WAN client probes the CPE's WAN IP on port 80")
def wan_probes_cpe(device_manager, bf_context):
    wan = device_manager.get_device_by_name("wan")
    cpe_wan_ip = bf_context.cpe.execute_command(
        "ip -4 -o addr show dev eth1 | awk '{print $4}'"
    ).split("/")[0]
    bf_context.last_probe = wan.execute_command(
        f"curl --max-time 5 -s -o /dev/null -w '%{{http_code}}' http://{cpe_wan_ip}:80; echo rc=$?"
    )


@then("the probe times out")
def probe_times_out(bf_context):
    # curl exit 28 == timeout, 7 == connection refused — either is "denied"
    assert "rc=28" in bf_context.last_probe or "rc=7" in bf_context.last_probe, (
        f"expected curl exit 28 or 7, got: {bf_context.last_probe!r}"
    )


@when("the LAN host issues an HTTP GET to a WAN server")
def lan_to_wan_http_get(device_manager, bf_context):
    wan = device_manager.get_device_by_name("wan")
    wan_ip = wan.execute_command(
        "ip -4 -o addr show | awk '{print $4}' | head -1"
    ).split("/")[0]
    bf_context.last_lan_curl = bf_context.lan.execute_command(
        f"curl --max-time 5 -s -o /dev/null -w '%{{http_code}}' http://{wan_ip}:80"
    )


@then("the WAN server returns 200 OK")
def wan_returns_200(bf_context):
    assert bf_context.last_lan_curl.strip() == "200", bf_context.last_lan_curl
```

- [ ] **Step 3: Confirm collection still works.**

```bash
pytest test_suites/pytest_fw/ --collect-only -k UC-CPE-FW-01
```

- [ ] **Step 4: Commit.**

```bash
git add examples/cpe-gateway/test_suites/pytest_fw/step_defs
git commit -m "feat(cpe-gateway): firewall_steps for UC-CPE-FW-01"
```

## Task 34: firewall_steps — UC-CPE-FW-02 port forwards

**Files:**
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/step_defs/firewall_steps.py`

| Step | Notes |
| --- | --- |
| `When the operator adds a port forward "{name}" via {channel}` | use `pick_route`; build PortMapping |
| `Then the rule is observable on the CPE via {channel}` | call `list_port_mappings` via the pinned route and assert the canonical PortMapping appears |
| `And a WAN client can reach the LAN service on the CPE's WAN IP` | curl from WAN with success |
| `When the operator removes the port forward "{name}" via {channel}` | call `remove_port_mapping` |
| `Then a WAN client cannot reach the LAN service` | curl from WAN — expect timeout/refused |

- [ ] **Step 1: Append step defs.**

```python
# Append to step_defs/firewall_steps.py

@when(parsers.parse('the operator adds a port forward "{name}" via {channel}'))
def add_port_forward(bf_context, name, channel):
    route = pick_route(bf_context.cpe, channel)
    fw: Firewall = route.firewall
    mapping = PortMapping(
        name=name,
        external_port=80,
        protocol="tcp",
        internal_host=bf_context.lan_host_ip,
        internal_port=80,
    )
    fw.add_port_mapping(mapping)
    bf_context.last_applied_channel = channel
    bf_context.last_mapping = mapping


@then(parsers.parse("the rule is observable on the CPE via {channel}"))
def rule_observable_via(bf_context, channel):
    route = pick_route(bf_context.cpe, channel)
    fw: Firewall = route.firewall
    seen = fw.list_port_mappings()
    assert any(
        m.name == bf_context.last_mapping.name and m == bf_context.last_mapping
        for m in seen
    ), f"port mapping {bf_context.last_mapping.name!r} not observable via {channel}; saw {seen!r}"


@when(parsers.parse('the operator removes the port forward "{name}" via {channel}'))
def remove_port_forward(bf_context, name, channel):
    route = pick_route(bf_context.cpe, channel)
    route.firewall.remove_port_mapping(name)


@then("a WAN client cannot reach the LAN service")
def wan_cannot_reach(device_manager, bf_context):
    wan = device_manager.get_device_by_name("wan")
    cpe_wan_ip = bf_context.cpe.execute_command(
        "ip -4 -o addr show dev eth1 | awk '{print $4}'"
    ).split("/")[0]
    rc_line = wan.execute_command(
        f"curl --max-time 5 -s -o /dev/null -w '%{{http_code}}' http://{cpe_wan_ip}:80; echo rc=$?"
    )
    assert "rc=0" not in rc_line, f"expected failure, got: {rc_line!r}"


@then("a WAN client can reach the LAN service on the CPE's WAN IP")
def wan_can_reach(device_manager, bf_context):
    wan = device_manager.get_device_by_name("wan")
    cpe_wan_ip = bf_context.cpe.execute_command(
        "ip -4 -o addr show dev eth1 | awk '{print $4}'"
    ).split("/")[0]
    code = wan.execute_command(
        f"curl --max-time 10 -s -o /dev/null -w '%{{http_code}}' http://{cpe_wan_ip}:80"
    )
    assert code.strip() == "200", f"expected 200, got {code!r}"
```

- [ ] **Step 2: Confirm collection.**

- [ ] **Step 3: Commit.**

```bash
git commit -am "feat(cpe-gateway): firewall_steps for UC-CPE-FW-02"
```

## Task 35: firewall_steps — UC-CPE-FW-03 egress block

**Files:**
- Modify: `examples/cpe-gateway/test_suites/pytest_fw/step_defs/firewall_steps.py`

- [ ] **Step 1: Append step defs.**

```python
@given('the LAN host has connectivity to two WAN destinations: "wan_blocked" and "wan_other"')
def two_wan_destinations(device_manager, bf_context):
    # Both destinations served by the same WAN container; distinguished by
    # the bf_context attribute name used to look them up. Swap in a second
    # container if/when the testbed grows one.
    wan = device_manager.get_device_by_name("wan")
    wan_ip = wan.execute_command(
        "ip -4 -o addr show | awk '{print $4}' | head -1"
    ).split("/")[0]
    bf_context.wan_blocked = wan_ip
    bf_context.wan_other   = wan_ip
    wan.execute_command("pkill -f 'http.server 80' || true")
    wan.execute_command("nohup python3 -m http.server 80 >/tmp/http.log 2>&1 &")


@when(parsers.parse('the admin adds an egress deny rule for the LAN host to "wan_blocked" via {channel}'))
def add_egress_deny(bf_context, channel):
    route = pick_route(bf_context.cpe, channel)
    rule = FirewallRule(
        name="egress-block-wan-blocked",
        action="deny",
        protocol="any",
        src_cidr=f"{bf_context.lan_host_ip}/32",
        dst_cidr=f"{bf_context.wan_blocked}/32",
        dst_port="any",
    )
    route.firewall.add_rule("lan-wan", rule)
    bf_context.last_rule = rule
    bf_context.last_rule_chain = "lan-wan"


@then(parsers.parse('the LAN host cannot reach "{label}"'))
def lan_cannot_reach(bf_context, label):
    target = getattr(bf_context, label)
    code = bf_context.lan.execute_command(
        f"curl --max-time 5 -s -o /dev/null -w '%{{http_code}}' http://{target}:80; echo rc=$?"
    )
    assert "rc=0" not in code, f"expected failure to {label!r} ({target}), got: {code!r}"


@then(parsers.parse('the LAN host can still reach "{label}"'))
def lan_can_still_reach(bf_context, label):
    target = getattr(bf_context, label)
    code = bf_context.lan.execute_command(
        f"curl --max-time 5 -s -o /dev/null -w '%{{http_code}}' http://{target}:80"
    )
    assert code.strip() == "200", code


@then(parsers.parse('the LAN host can reach "{label}" again'))
def lan_can_reach_again(bf_context, label):
    lan_can_still_reach(bf_context, label)


@when(parsers.parse('the admin removes the egress deny rule via {channel}'))
def remove_egress_deny(bf_context, channel):
    route = pick_route(bf_context.cpe, channel)
    route.firewall.remove_rule(bf_context.last_rule_chain, bf_context.last_rule.name)
```

- [ ] **Step 2: Confirm collection.**

- [ ] **Step 3: Commit.**

```bash
git commit -am "feat(cpe-gateway): firewall_steps for UC-CPE-FW-03"
```

## Task 36: parity_steps — UC-CPE-FW-04 cross-channel parity

**Files:**
- Create: `examples/cpe-gateway/test_suites/pytest_fw/step_defs/parity_steps.py`

The "via X readback via Y" assertions for UC-CPE-FW-04 reuse the `the rule is observable on the CPE via {channel}` step from Task 34. The unique assertion is the canonical-equality check.

- [ ] **Step 1: Write step defs.**

```python
# step_defs/parity_steps.py
"""Cross-channel parity assertions for UC-CPE-FW-04."""

from pytest_bdd import parsers, then

from ._helpers import pick_route


@then(parsers.parse(
    "the canonical PortMapping read via {channel} equals the one applied via {applied_channel}"
))
def canonical_portmapping_equal(bf_context, channel, applied_channel):
    route = pick_route(bf_context.cpe, channel)
    seen = route.firewall.list_port_mappings()
    matches = [m for m in seen if m.name == bf_context.last_mapping.name]
    assert matches, (
        f"{bf_context.last_mapping.name!r} not visible via {channel}; saw {seen!r}"
    )
    assert matches[0] == bf_context.last_mapping, (
        f"canonical PortMapping read via {channel} != applied via {applied_channel};"
        f" got {matches[0]!r} vs {bf_context.last_mapping!r}"
    )
```

- [ ] **Step 2: Confirm collection picks the new step.**

- [ ] **Step 3: Commit.**

```bash
git add examples/cpe-gateway/test_suites/pytest_fw/step_defs/parity_steps.py
git commit -m "feat(cpe-gateway): parity_steps for UC-CPE-FW-04"
```

## Task 37: reboot_steps — UC-CPE-FW-05 reboot persistence

**Files:**
- Create: `examples/cpe-gateway/test_suites/pytest_fw/step_defs/reboot_steps.py`

Uses the testoperations function from Task 26.

- [ ] **Step 1: Write step defs.**

```python
# step_defs/reboot_steps.py
"""Reboot persistence steps for UC-CPE-FW-05."""

from pytest_bdd import parsers, then, when

from testoperations.tr069_server import (
    RecoveryResult,
    reboot_via_tr069_and_observe_recovery,
)
from testprotocols.devices.infra import AcsDevice


@when(parsers.parse("the operator reboots the CPE via {channel}"))
def reboot_via_channel(device_manager, bf_context, channel):
    assert channel == "tr069", "only TR-069 reboot is in scope for UC-CPE-FW-05"
    acs = device_manager.get_device_by_type(AcsDevice)
    bf_context.recovery_result = reboot_via_tr069_and_observe_recovery(
        tr069_server=acs.tr069_server,
        target_lifecycle=bf_context.cpe,        # CpeDevice composes DeviceLifecycle
        target_management=bf_context.cpe,       #             ... and DeviceManagement
        target_id=bf_context.cpe._cwmp_id,
        timeout=180.0,
    )


@then(parsers.parse("the CPE returns to service within {seconds:d} seconds"))
def cpe_returns_within(bf_context, seconds: int):
    result: RecoveryResult = bf_context.recovery_result
    assert result.recovery_seconds <= seconds, (
        f"CPE recovery took {result.recovery_seconds:.1f}s; SLO is {seconds}s"
    )
```

- [ ] **Step 2: Confirm collection.**

- [ ] **Step 3: Commit.**

```bash
git add examples/cpe-gateway/test_suites/pytest_fw/step_defs/reboot_steps.py
git commit -m "feat(cpe-gateway): reboot_steps for UC-CPE-FW-05"
```

---

# Phase 9 — End-to-end validation

The whole stack runs against the live testbed. The five UCs go green (or the failures get classified as real bugs vs SUT SLO misses).

## Task 38: Full-testbed smoke

**Files:** none (operational task).

- [ ] **Step 1: Bring up the full testbed.**

```bash
docker compose -p vitro-bdd-cpe -f raikou/docker-compose-cpe.yaml up -d
sleep 60
```

- [ ] **Step 2: Power-cycle the RPi.**

Manual: physical power-cycle or remote PDU command. Wait until the prplOS login prompt is on `/dev/ttyUSB0`.

- [ ] **Step 3: Verify CPE registers with the ACS.**

```bash
curl -s http://172.25.1.40:7557/devices | jq 'length'
```

Expected: 1 (the CPE).

- [ ] **Step 4: Verify device-manager registration via a `--collect-only` pytest run.**

```bash
pytest test_suites/pytest_fw/ --collect-only \
  --board-name cpe-gateway \
  --inventory-config vitro_config/inventory.json \
  --env-config vitro_config/environment.json
```

Expected: 7 scenarios collected (1 + 2 + 2 + 3 + 1 across the five features), no `isinstance(driver, CpeDevice)` registration errors. If a registration error fires, identify the missing attribute and add a matching `_NotImplementedStub` in `rpi_prplos_cpe.py`.

## Task 39: Run UC-CPE-FW-01 / -02 / -03

**Files:** none.

- [ ] **Step 1: Run UC-CPE-FW-01.**

```bash
pytest test_suites/pytest_fw/ -v -k UC-CPE-FW-01 \
  --board-name cpe-gateway \
  --inventory-config vitro_config/inventory.json \
  --env-config vitro_config/environment.json
```

Expected: PASS.

Common failures and fixes:
- WAN container interface name mismatch in step text — adjust the `ip -o addr show dev <iface>` calls.
- LAN HTTP service not actually listening — check the LAN container has python3 installed; if not, swap to `busybox httpd -p 80 -h /tmp`.

- [ ] **Step 2: Run UC-CPE-FW-02 (both channels).**

```bash
pytest test_suites/pytest_fw/ -v -k UC-CPE-FW-02 \
  --board-name cpe-gateway \
  --inventory-config vitro_config/inventory.json \
  --env-config vitro_config/environment.json
```

Expected: 2 scenarios pass.

- [ ] **Step 3: Run UC-CPE-FW-03 (both channels).**

```bash
pytest test_suites/pytest_fw/ -v -k UC-CPE-FW-03 \
  --board-name cpe-gateway \
  --inventory-config vitro_config/inventory.json \
  --env-config vitro_config/environment.json
```

Expected: 2 scenarios pass.

- [ ] **Step 4: Commit fix-ups.**

For each glue fix discovered during execution, commit a small targeted patch with a clear message — e.g. `fix(cpe-gateway): adjust WAN interface name in step`.

## Task 40: Run UC-CPE-FW-04 + UC-CPE-FW-05

**Files:** none.

- [ ] **Step 1: Run UC-CPE-FW-04.**

```bash
pytest test_suites/pytest_fw/ -v -k UC-CPE-FW-04 \
  --board-name cpe-gateway \
  --inventory-config vitro_config/inventory.json \
  --env-config vitro_config/environment.json
```

Expected: 3 scenarios pass.

If canonical-equality fails: inspect the actual `PortMapping` models read via both routes. If a TR-181 field is missing or carries a default value not present in UCI, the canonical models will differ. Resolve by either (a) refining the TR-069 impl to read the missing field, or (b) accepting that the parity claim is over a subset and updating the L0 markdown + assertion.

- [ ] **Step 2: Run UC-CPE-FW-05.**

```bash
pytest test_suites/pytest_fw/ -v -k UC-CPE-FW-05 \
  --board-name cpe-gateway \
  --inventory-config vitro_config/inventory.json \
  --env-config vitro_config/environment.json
```

Expected: 1 scenario passes within the 120-second SLO.

If recovery exceeds the SLO: the failure is a *signal*, not a test bug. Confirm whether the SUT actually exceeds a defensible production SLO; if so, file an issue against the prplOS image rather than silently raising the SLO.

- [ ] **Step 3: Run all five UCs together.**

```bash
pytest test_suites/pytest_fw/ -v \
  --board-name cpe-gateway \
  --inventory-config vitro_config/inventory.json \
  --env-config vitro_config/environment.json
```

Expected: 7/7 scenarios pass.

- [ ] **Step 4: Capture the green run.**

```bash
pytest test_suites/pytest_fw/ \
  --board-name cpe-gateway \
  --inventory-config vitro_config/inventory.json \
  --env-config vitro_config/environment.json \
  --junitxml=test_suites/pytest_fw/last-green.xml
git add test_suites/pytest_fw/last-green.xml
git commit -m "test(cpe-gateway): capture full green run across all 5 UCs"
```

---

# Phase 10 — Documentation

## Task 41: Example README

**Files:**
- Create: `examples/cpe-gateway/README.md`
- Reference pattern: `examples/sip-telephony/README.md`

- [ ] **Step 1: Write the README.**

```markdown
# CPE Gateway Firewall (Vitro Example)

End-to-end automation example demonstrating a CPE acting as the LAN/WAN
security boundary. Five system use cases (UC-CPE-FW-01..05) exercise
operator and admin firewall policy through two transports — UCI / `fw4`
and TR-069 / CWMP via GenieACS — and assert cross-channel parity plus
reboot persistence.

## Quick Start

```bash
# 1. Create a self-contained virtual environment
uv venv --python 3.12 --seed .venv-3.12
source .venv-3.12/bin/activate

# 2. Install vitro core (from PyPI), the test-side packages (local
#    editable), the CPE plugin, and pytest-bdd.
uv pip install vitro
uv pip install -e /path/to/testprotocols/packages/testprotocols
uv pip install -e /path/to/testprotocols/packages/testoperations
uv pip install -e /path/to/pytest-palco   # branch: vitro (provides pytest-vitro)
uv pip install -e vitro_plugins/cpe/
uv pip install "pytest-bdd>=8.1" pytest pexpect requests

# 3. Start the testbed
docker compose -p vitro-bdd-cpe -f raikou/docker-compose-cpe.yaml up -d
# wait ~60s for ACS to settle, then power-cycle the RPi CPE

# 4. Run tests
pytest test_suites/pytest_fw/ \
    --board-name cpe-gateway \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json
```

## Five-Layer Architecture

| Layer | Location |
|-------|----------|
| L0 — System Use Cases | `test_suites/system_use_cases/` |
| L1 — Gherkin Features | `test_suites/pytest_fw/features/` |
| L2 — Step Definitions | `test_suites/pytest_fw/step_defs/` |
| L3 — Operations       | `testoperations.tr069_server` |
| L4 — Protocols + Devices | `testprotocols.devices.cpe.CpeDevice` + `testprotocols.devices.infra.AcsDevice` + this example's `vitro_plugins/cpe/cpe_plugin/devices/{rpi_prplos_cpe,genieacs_acs}.py` |

## Use Cases

| Use Case | Feature File |
|----------|--------------|
| UC-CPE-FW-01 Default WAN-LAN deny posture     | `UC-CPE-FW-01 Default WAN-LAN deny posture.feature` |
| UC-CPE-FW-02 Inbound port forward             | `UC-CPE-FW-02 Inbound port forward.feature` |
| UC-CPE-FW-03 LAN egress block                 | `UC-CPE-FW-03 LAN egress block.feature` |
| UC-CPE-FW-04 Cross-channel parity             | `UC-CPE-FW-04 Cross-channel parity.feature` |
| UC-CPE-FW-05 Firewall persistence across reboot | `UC-CPE-FW-05 Firewall persistence across reboot.feature` |

## Testbed

- Raspberry Pi 4 running prplOS (under test, on USB serial console `/dev/ttyUSB0` @ 115200).
- Two USB-Ethernet dongles (LAN + WAN), bridged through Raikou OVS.
- 7 containers via Raikou: router, wan, dhcp, lan, acs, mongo, log-collector.
- Pinned image tags in `docs/image-versions.md`.

## Route Convention

`RpiPrplosCpe` exposes two routes:

- `cpe.uci.firewall` — UCI / `fw4` on the CPE (default route; also bound as
  `cpe.firewall` / `cpe.firewall_zones`).
- `cpe.tr069.firewall` — TR-069 / CWMP via the GenieACS NBI.

`tr181-path-mapping.md` is the single source of truth for which TR-181
paths back which methods.

## Tear-down

```bash
docker compose -p vitro-bdd-cpe -f raikou/docker-compose-cpe.yaml down
```
```

- [ ] **Step 2: Commit.**

```bash
git add examples/cpe-gateway/README.md
git commit -m "docs(cpe-gateway): example README"
```

---

# Self-review notes

After writing this plan, a pass against the source spec produced these alignment items:

1. **Spec coverage.** Every greenfield item maps to a phase; every UC has a task in Phase 7; every pre-plan checklist item is covered in Phase 0 (probe, image tags, NBI mapping inside Tasks 10–12, sibling reuse in Task 24, reboot SLO in Task 31).
2. **No `LinuxDevice` / no `palco-linux-bases` references.** Drivers subclass `VitroDevice` directly. Connection glue (`_connect.py`) and Linux iface helpers (`_linux_iface.py`) live in the plugin's `devices/` directory, mirroring `examples/sip-telephony`.
3. **Tr069Server signatures.** Tests and impls match the canonical contract in `testprotocols.tr069_server` (keyword `cpe_id`; `Reboot(CommandKey, cpe_id)`; `AddObject(param, param_key, cpe_id)`; `GPN(param, next_level, ...)`).
4. **CpeConnectionStatus fields.** Match the dataclass in `testprotocols.models.tr069`: `online`, `last_inform_time`, `cached_manufacturer`, `cached_model`, `cached_serial_number`, `cached_hardware_version`, `cached_software_version` — no invented `cpe_id` / `manufacturer_oui` / `product_class`.
5. **CpeDevice satisfaction.** `RpiPrplosCpe` uses `_NotImplementedStub` instances for the Wi-Fi / device-management / lifecycle / NAT / conntrack / NTP capabilities so `isinstance(driver, CpeDevice)` passes at registration time; calling any unimplemented method raises `NotImplementedError` pointing at the missing capability by name.
6. **`FirewallRule` / `PortMapping` field shape.** Tests construct rules with all required fields per `testprotocols.models.firewall` (name, action, protocol, src_cidr, dst_cidr, dst_port).
7. **Two-repo discipline.** Task 26 lives in `testprotocols`; the working-directory section at the top calls this out; the task itself begins and ends with explicit `cd` commands.

---

# Execution

Plan complete and saved to `docs/superpowers/plans/2026-05-18-cpe-gateway-firewall.md`. Two execution options:

**1. Subagent-Driven (recommended)** — dispatch a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — execute tasks in this session using executing-plans, batch execution with checkpoints.
