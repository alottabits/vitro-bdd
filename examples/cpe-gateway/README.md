# CPE Gateway (Vitro Example)

Automated testing of a residential CPE gateway's firewall behaviour against a
real **Raspberry Pi 4 running prplOS** connected to a containerized
ISP simulator. The CPE is driven through its serial console (picocom) and
provisioned at boot via TR-069 against a containerized ACS — the same path a
real deployment uses. BDD scenarios cover the firewall default-deny posture,
port-forward add/remove, LAN egress block, and persistence across reboot.

The example ships **both a pytest-bdd suite and a Robot Framework suite**
covering the same five scenarios — the architecture's framework-portability
promise demonstrated end-to-end. Pick whichever runner fits your team's
existing pipeline; the underlying capability protocols, drivers,
testoperations, and testbed are reused unchanged.

## Quick Start

```bash
# 1. Create a self-contained virtual environment
uv venv --python 3.12 --seed .venv-3.12
source .venv-3.12/bin/activate

# 2. Install vitro + pytest-vitro (from PyPI), the test-side packages
#    (local editable from the testprotocols monorepo), the CPE plugin,
#    pytest-bdd, plus Robot Framework and the vitro Robot bridge if you
#    want to run the Robot suite (the latter isn't on PyPI yet).
uv pip install vitro pytest-vitro
uv pip install -e /path/to/testprotocols/packages/testprotocols
uv pip install -e /path/to/testprotocols/packages/testoperations
uv pip install -e vitro_plugins/cpe/
uv pip install "pytest-bdd>=8.1" pytest pytest-html pexpect requests
uv pip install robotframework -e /path/to/robotframework-vitro/  # optional

# 3. Connect the RPi
#    - USB serial cable to /dev/ttyUSB0 (115200 8N1)
#    - WAN-side USB-Ethernet dongle (enx00e04c5b7570 → cpe-rtr bridge)
#    - LAN-side USB-Ethernet dongle (enx00e04c327b58 → lan-cpe bridge)
#    Adjust the dongle names in raikou/config_cpe.json to match your hardware.

# 4. Start the ISP simulator (containerized router + WAN endpoints + ACS)
docker compose -p vitro-bdd-cpe -f raikou/docker-compose-cpe.yaml up -d

# 5. Run BDD scenarios (the CPE is power-cycled by the boot hook;
#    initial bring-up takes ~120s while the CPE reboots and informs the ACS)
pytest test_suites/pytest_fw/ \
    --board-name cpe-gateway \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json
```

The `--skip-boot` flag attaches to a CPE that's already running clean —
useful for iterative scenario work without paying the ~2-minute reboot
budget on every run.

## Five-Layer Architecture

| Layer | Location |
|-------|----------|
| L0 — System Use Cases | `test_suites/system_use_cases/` |
| L1 — Gherkin Features | `test_suites/pytest_fw/features/` |
| L2 — Step Definitions | `test_suites/pytest_fw/step_defs/firewall_steps.py` |
| L3 — Operations | `testoperations.firewall`, `testoperations.network_endpoint` (in the `testprotocols` monorepo) |
| L4 — Protocols + Devices | `testprotocols.devices.cpe.CpeDevice`, `WanServerDevice`, `LanClientDevice` + this example's `vitro_plugins/cpe/cpe_plugin/devices/{rpi_prplos_cpe, linux_substrate, genieacs_acs}.py` |

Step definitions are protocol-typed end to end — no `device.execute_command(...)`
or `device.config[...]` calls. Capability access goes through typed namespaces
on the device handles (`cpe.firewall.add_port_mapping(...)`,
`actor.http_client.curl(...)`, `cpe.device_lifecycle.wait_for_boot(timeout_s=...)`,
etc.). Vendor-specific concerns (UCI zone naming, prplOS console quirks) live
inside the driver impls in `vitro_plugins/cpe/cpe_plugin/devices/impls/`.

For the canonical model behind these five layers, see the project-level
[architecture overview](../../docs/architecture/architecture-overview.md).

## Use Cases

Each use case is implemented in both `pytest_fw/features/` and
`robot_fw/tests/`. The pytest-bdd `.feature` files use Gherkin; the Robot
`.robot` files use Robot syntax. Both delegate to the same protocol-typed
device handles.

| Use Case | pytest-bdd feature | Robot test | Scenarios |
|----------|--------------------|------------|-----------|
| UC-CPE-FW-01 Default WAN-LAN deny posture | `UC-CPE-FW-01 Default WAN-LAN deny posture.feature` | `UC-CPE-FW-01_Default_WAN-LAN_deny_posture.robot` | 1 (Main) |
| UC-CPE-FW-02 Inbound port forward | `UC-CPE-FW-02 Inbound port forward.feature` | `UC-CPE-FW-02_Inbound_port_forward.robot` | 2 (Main + 1.a wrong-port extension) |
| UC-CPE-FW-03 LAN egress block | `UC-CPE-FW-03 LAN egress block.feature` | `UC-CPE-FW-03_LAN_egress_block.robot` | 1 (Main) |
| UC-CPE-FW-05 Firewall persistence across reboot | `UC-CPE-FW-05 Firewall persistence across reboot.feature` | `UC-CPE-FW-05_Firewall_persistence_across_reboot.robot` | 1 (Main) |

All 5 scenarios run in ~95s wall-clock under either framework. UC-CPE-FW-05
dominates the budget (~70s) because of the CPE reboot + ACS re-registration
wait.

## Testbed

Hybrid physical + virtual topology. The RPi-attached prplOS CPE is the
device under test; everything else is containerized via Raikou OVS.

**Physical:**
- Raspberry Pi 4 running prplOS, accessed via USB serial (`/dev/ttyUSB0`, 115200 8N1).
- Two USB-Ethernet dongles wiring the RPi to the host's WAN- and LAN-side OVS bridges.

**Containerized (Raikou OVS, all `network_mode: none`):**

| Container | Image | Role | Networks |
|-----------|-------|------|----------|
| `router` | `test-components/router:v1.2.0` | ISP edge router; bridges `cpe-rtr` ↔ `rtr-wan` | `cpe-rtr` (10.1.1.1) + `rtr-wan` (172.25.1.1) + `rtr-uplink` |
| `wandevice1` | `test-components/wan:v1.2.0` | WAN-side test endpoint (lighttpd on :80) | `rtr-wan` (172.25.1.2) |
| `wandevice2` | `test-components/wan:v1.2.0` | Second WAN endpoint (used as `wan_client` actor) | `rtr-wan` (172.25.1.3) |
| `lan` | `test-components/lan:v1.2.0` | LAN-side test endpoint; DHCP client | `lan-cpe` (DHCP from CPE; observed at `192.168.10.234`) |
| `dhcp` | `test-components/dhcp:v1.2.0` | DHCP server for the rtr-wan side | `rtr-wan` (172.25.1.20) |
| `acs` | `test-components/acs:v1.2.0` | GenieACS — TR-069 ACS for CPE provisioning + reboot verification | `rtr-wan` (172.25.1.40) + `mgmt` (192.168.55.11) |
| `mongo` | `mongo:4.4` | Internal ACS state store; not exposed on `mgmt` | (ACS-internal) |
| `log-collector` | `fluent/fluent-bit:3.2` | Tails all container logs into `raikou/logs/cpe-testbed.log` | n/a |

**Bridges:**
- `mgmt` (192.168.55.0/24) — host-reachable SSH (root/bigfoot1) for test orchestration
- `cpe-rtr` (10.1.1.0/24) — CPE WAN side
- `lan-cpe` — CPE LAN side, DHCP-assigned by the CPE
- `rtr-wan` (172.25.1.0/24) — ISP-side data plane
- `rtr-uplink` (172.25.2.0/24) — router image entrypoint requirement (unused by tests)

The CPE's WAN interface (`eth1`) gets its IP from the router via DHCP — the
exact address varies (observed range `10.1.1.20–.30`); tests resolve it
dynamically via `cpe.wan_endpoint.get_ipv4_addr()`.

Container image tags and SHA digests are pinned in
[`docs/image-versions.md`](docs/image-versions.md) — check there before
bumping any image or when diagnosing a "wrong digest got pulled" issue.

## Plugin

Lives in `vitro_plugins/cpe/cpe_plugin/`, distributed via the `vitro`
entry-point group.

| Driver | Class | Device archetype | Notable capability impls |
|--------|-------|------------------|--------------------------|
| `rpi_prplos_cpe.py` | `RpiPrplosCpe` | `CpeDevice` | `UciFirewall`, `UciFirewallZones`, `LinuxIpInterfaceImpl`, `IcwmpdTr069Client`, `AcsRebootDeviceLifecycle`, `NcNetworkProbeImpl`, `IpInterfaceEndpoint` (wan_endpoint + lan_endpoint) |
| `linux_substrate.py` (`WanServer`) | `WanServer` | `WanServerDevice` | `CurlHttpClientImpl`, `NcNetworkProbeImpl`, `InventoryDataPlaneEndpoint` |
| `linux_substrate.py` (`LanClient`) | `LanClient` | `LanClientDevice` | `CurlHttpClientImpl`, `NcNetworkProbeImpl`, `LinuxIpInterfaceImpl`, `LiveInterfaceDataPlaneEndpoint` (queries the DHCP-assigned eth1 IP at runtime) |
| `genieacs_acs.py` | `GenieacsAcs` | `AcsDevice` | `GenieacsTr069Server`, `HostPacketFilter`, `TcpdumpCapture`, `ScpFileTransfer` |

The table lists the notable impls each driver attaches; see the driver
source for the full set (including `_NotImplementedStub` slots for
out-of-scope capability namespaces).

Capability impls live under `cpe_plugin/devices/impls/`:
`uci.py` (UCI firewall + zones), `linux_net.py` (ip_interface),
`http_client.py` (`CurlHttpClientImpl`), `network_probe.py`
(`NcNetworkProbeImpl`), `endpoints.py` (`IpInterfaceEndpoint`,
`InventoryDataPlaneEndpoint`, `LiveInterfaceDataPlaneEndpoint`),
`lifecycle.py` (`AcsRebootDeviceLifecycle`), `cpe_tr069.py`, `genieacs.py`.

## Role-Table Device Discovery

Scenarios declare the devices they need via a Background datatable using
**semantic location labels** (`WAN` / `LAN`), not inventory device names:

```gherkin
Given the following devices are required for this use case:
  | role        | network_location |
  | wan_server  | WAN              |
  | wan_client  | WAN              |
  | lan_server  | LAN              |
```

The step def maps locations to protocol classes
(`WAN` → `WanServerDevice`, `LAN` → `LanClientDevice`), looks up matching
devices via `device_manager.get_devices_by_type(...)`, sorts by inventory
name for determinism, and assigns to roles in row order. The CPE is bound
separately via `device_manager.get_device_by_type(CpeDevice)` in the
"factory-default firewall state" Given step. No inventory-name strings
appear anywhere in the feature files.

## CPE Reboot Lifecycle

`RpiPrplosCpe.cli.device_lifecycle` is an `AcsRebootDeviceLifecycle` impl
that satisfies `testprotocols.device_lifecycle.DeviceLifecycle`. The boot
hook (`vitro_device_boot`) and the UC-CPE-FW-05 step defs share the
same impl:

1. `reset()` captures a wall-clock baseline (`datetime.now(timezone.utc)`)
   *before* sending the `reboot` command. The order matters: any later
   check compares against this baseline, so a fast Boot Inform must not
   beat the timestamp capture.
2. `wait_for_boot(timeout_s=...)` polls the ACS via
   `tr069_server.get_cpe_connection_status(cpe_id)` until
   `last_boot_time > baseline`. Stale pre-reboot records (which the ACS
   retains indefinitely) are correctly rejected. Raises `TimeoutError` if
   no fresh Boot Inform arrives within the budget.

The UC-CPE-FW-05 scenario then gates the next data-plane probe behind
`the lan_server recovers its LAN network connectivity within 30 seconds`
— a polling step backed by
`testoperations.network_endpoint.wait_for_endpoint_ready`. The LAN
container's DHCP lease drops when the CPE reboots; without this gate, the
following `wan_client → lan_server` probe would race the lease
re-acquisition.

## Inventory & Environment

- `vitro_config/inventory.json` — per-testbed device list (mapped to
  drivers by `device_type`). The LAN entry carries `data_plane_iface: "eth1"`
  because `eth0` on that container is the management bridge (192.168.55.8)
  attached by Raikou; `eth1` is the CPE-DHCP'd data plane.
- `vitro_config/environment.json` — environment-specific values not in
  inventory: CPE iface names, CWMP user, ambient-services IPs, etc.

## Running Tests

### pytest-bdd

```bash
# Unit tests only (no testbed required, ~3s)
pytest test_suites/pytest_fw/unit -v

# All BDD scenarios live against the running testbed (~95s), with a
# self-contained HTML report written under reports/
pytest test_suites/pytest_fw/ \
    --board-name cpe-gateway \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    --html=reports/pytest-bdd.html --self-contained-html

# A single scenario by name fragment (no spaces/dashes in -k filter)
pytest test_suites/pytest_fw/ \
    --board-name cpe-gateway \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    -k "UCCPEFW02Main" \
    --html=reports/pytest-bdd-uc02-main.html --self-contained-html

# Skip the boot reboot when iterating on scenarios (testbed must already
# be in a clean post-boot state; not valid for UC-FW-05 which needs the
# ACS reference cached during vitro_device_boot)
pytest test_suites/pytest_fw/ \
    --board-name cpe-gateway \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    --skip-boot \
    --html=reports/pytest-bdd.html --self-contained-html
```

The HTML report uses [`pytest-html`](https://pytest-html.readthedocs.io/);
`--self-contained-html` inlines CSS/JS so the report is a single file you
can attach to a bug report or CI artifact. Each scenario's "Captured log
call" section in the report shows a per-step Gherkin trace
(`Given/When/Then ... PASS|FAIL`) emitted by `pytest_bdd_*_step` hooks in
`conftest.py`; set `BDD_VERBOSE_FIXTURES=1` to also surface pytest-bdd's
fixture-provider DEBUG logging when troubleshooting step resolution. The
`reports/` directory is gitignored.

Unit tests live under `test_suites/pytest_fw/unit/`. The
`test_step_defs/` subdirectory has unit tests for the BDD step defs;
the rest cover plugin drivers and capability impls.

### Robot Framework

```bash
# Keyword unit tests (no testbed required, ~0.2s)
pytest test_suites/robot_fw/utest/ -v

# All Robot scenarios live against the testbed via the vitrorobot wrapper.
# Robot natively emits report.html / log.html / output.xml into --outputdir.
vitrorobot \
    --board-name cpe-gateway \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    --outputdir reports/robot \
    test_suites/robot_fw/tests/

# A single Robot test case by name (Robot accepts spaces and dashes here)
vitrorobot \
    --board-name cpe-gateway \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    --outputdir reports/robot-uc02-main \
    -t "UC-CPE-FW-02-Main: *" \
    test_suites/robot_fw/tests/UC-CPE-FW-02_Inbound_port_forward.robot

# Skip the boot reboot when iterating (same UC-FW-05 caveat as pytest-bdd)
vitrorobot \
    --board-name cpe-gateway \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    --outputdir reports/robot \
    --skip-boot \
    test_suites/robot_fw/tests/
```

`vitrorobot` is a thin wrapper around `robot` that wires the
`VitroListener` plus the same `--board-name` / `--inventory-config` /
`--env-config` arguments pytest-vitro uses. Any extra arguments are
forwarded to `robot` (e.g. `--outputdir`, `--include`, `--exclude`,
`--variable`). Open `reports/robot/report.html` in a browser for the
summary view; `log.html` has the per-keyword execution detail. The
`reports/` directory is gitignored.

Robot keyword unit tests live under `test_suites/robot_fw/utest/test_keywords/`
and are pure pytest — they load the keyword library via
`firewall_keywords_loader.py` so they don't go through Robot's runner.

## Troubleshooting

- **`uci show firewall` parsing returns 0 entries even when redirects
  exist** — make sure the regex tolerates both named (`firewall.cfg100=…`)
  and anonymous (`firewall.@redirect[0]=…`) section forms, and strip `\r`
  from the console output before applying multiline regexes. Both are
  handled by `UciFirewall` since `cd13235`.
- **Port forward registers but traffic isn't routed** — check the LAN
  device's data-plane IP. Inventory's `data_plane_iface` must point at
  the CPE-DHCP'd interface (`eth1` on this testbed), not the management
  bridge interface (`eth0`).
- **WAN→LAN HTTP probe returns HTTP 000** — that's a TCP refused, not a
  HTTP error. Most likely cause: the port forward's `internal_host`
  resolved to the management IP instead of the LAN-side DHCP IP.
- **`pytest -k "UCCPEFW02-Main"` matches nothing** — pytest-bdd strips
  dashes from scenario names in the test-function identifier; use
  `UCCPEFW02Main` (no dashes, no spaces).

## Logs

Per-container logs are aggregated into `raikou/logs/cpe-testbed.log` by
the `log-collector` Fluent Bit sidecar. The CPE's own console output is
visible in pytest's DEBUG logging (`pexpect.cpe.console`) when running
with `-v -s`.
