# Must Fix: SD-WAN Plugin Structural Satisfaction Deficits

Similar to the issues found in the `sip-telephony` plugin, the `sdwan-digital-twin` plugin's device drivers currently fail to completely satisfy the structural shapes expected by their corresponding device archetypes in `testprotocols/devices`. This will cause the `device_manager` to reject them at boot when it calls `isinstance(driver, DeviceProtocol)`.

Here is the breakdown of the discrepancies and what must be fixed:

## 1. `LinuxSdwanRouter` (`linux_sdwan_router`)
Archetype `SdwanRouterDevice` requires:
- `routing: Router`
- `sdwan_policy: SdwanPolicyManager`
- `netem: NetemController`
- `ip_interface: IpInterface`
- `pcap: PcapCapture`
- `nat: Nat`
- `conntrack: Conntrack`

**Issues:**
1. **Misnamed Capability:** It assigns `self.router = self._RouterImpl(self)` instead of `self.routing = ...`.
2. **Missing Capabilities:** It entirely lacks implementations for `netem`, `ip_interface`, and `pcap`. (Even if the router delegates these to the substrate's native command-execution methods, they must be exposed via inner classes assigned to the correct namespace).

## 2. `LinuxTrafficController` (`linux_traffic_controller`)
Archetype `TrafficControllerDevice` requires:
- `netem: NetemController`
- `ip_interface: IpInterface`

**Issues:**
1. **Missing Capability:** It assigns `self.netem` but lacks an inner class for `self.ip_interface`.

## 3. `IperfTrafficGenerator` (`iperf_traffic_generator`)
Archetype `IperfTrafficGeneratorDevice` requires:
- `iperf_generator: IperfGenerator`
- `ip_interface: IpInterface`

**Issues:**
1. **Missing Capability:** It assigns `self.iperf_generator` but lacks an inner class for `self.ip_interface`.

## 4. `PlaywrightQoeClient` (`playwright_qoe_client`)
Archetype `QoeClientDevice` (registered as `"linux_qoe_client"`) requires:
- `qoe_browser: QoeBrowser`
- `ip_interface: IpInterface`
- `dhcp_client: DhcpClient`

**Issues:**
1. **Device Type Name Mismatch:** The plugin registers it as `"playwright_qoe_client"`, but the standard archetype in `testprotocols/devices/client.py` uses `"linux_qoe_client"`. Either the device string in the plugin should match `"linux_qoe_client"`, or a custom testbed-specific device protocol needs to be created inside `vitro_plugins/sdwan/protocols/`.
2. **Missing Capabilities:** It lacks implementations for `ip_interface` and `dhcp_client`.

## 5. `LinuxStreamingServer` (`linux_streaming_server`)
**Issues:**
1. **Missing Archetype:** `testprotocols` defines the `StreamingServer` capability protocol, but there is no `StreamingServerDevice` archetype defined in `testprotocols/devices/` (e.g., in `infra.py` or a new `streaming.py`).
2. **Missing Capabilities:** Assuming an archetype is created, it will likely require `ip_interface`, `pcap`, etc. Currently, the driver only assigns `self.streaming_server`.

## Recommended Fix Strategy
For all missing capabilities (`ip_interface`, `dhcp_client`, `pcap`, `netem`), inner wrapper classes should be added to the respective drivers, delegating to the substrate's native command-execution methods where applicable.

For example, to fix the missing `ip_interface`:
```python
class _IpInterfaceImpl:
    def __init__(self, device): self._device = device
    def get_interface_ipv4addr(self, interface: str) -> str: return self._device.get_interface_ipv4addr(interface)
    # ... wrap other required IpInterface methods ...
```
Then assign `self.ip_interface = self._IpInterfaceImpl(self)` in `__init__`.

---

## Status — 2026-05-02 — ALL ITEMS ADDRESSED

All five deficits originally listed above have been resolved. The plugin and its tests now structurally satisfy every device archetype they target, mypy is clean (default *and* `--strict` on the step defs), and ruff is clean.

> **Heads-up on the original framing:** The opening claim that `device_manager`
> rejects drivers at *boot/registration* via `isinstance(driver, DeviceProtocol)`
> turned out to be incorrect — vitro's `device_manager.register_device` does
> NOT do an isinstance check; it just calls `pluggy.register`. The `isinstance`
> gate runs at *retrieval* time inside `get_device_by_type` /
> `get_devices_by_type`. The deficits flagged here therefore did not break
> boot, but they DO break (and did break) Protocol-typed lookups once tests
> stopped importing concrete drivers — see commit `53c5b6c` for the step-def
> refactor that exposed this. All structural-satisfaction fixes still landed
> (and were necessary for the architectural payoff to be real).

### Resolutions

| # | Original issue | Resolution | Commit(s) |
|---|---|---|---|
| 1 | `LinuxSdwanRouter` misnamed `self.router`, missing `netem` / `ip_interface` / `pcap` | Renamed `self.router` → `self.routing` (matches archetype's `routing: Router` attr); added `_IpInterfaceImpl` + `_PcapCaptureImpl` wrappers; **netem requirement dropped from `SdwanRouterDevice`** because real testbeds put netem on `TrafficControllerDevice` (intermediate traffic shapers), not on the router itself — see testprotocols `SPLITS.md` | testprotocols `19dda57` + vitro-bdd `23644f0` |
| 2 | `LinuxTrafficController` missing `ip_interface` | Added `_IpInterfaceImpl` wrapper | `23644f0` |
| 3 | `IperfTrafficGenerator` missing `ip_interface` | Added `_IpInterfaceImpl` wrapper | `23644f0` |
| 4 | `PlaywrightQoeClient` device-type mismatch (`playwright_qoe_client` vs archetype's `linux_qoe_client`) + missing `ip_interface` / `dhcp_client` | Renamed `device_type` to `linux_qoe_client` (option **a**); updated entry-point dict in `sdwan_plugin/__init__.py` and `vitro_config/inventory.json`; added `_IpInterfaceImpl` + `_DhcpClientImpl` wrappers | `23644f0` |
| 5 | Missing `StreamingServerDevice` archetype | Defined plugin-local in `vitro_plugins/sdwan/sdwan_plugin/protocols/streaming.py` (option **b**); auto-imported via plugin `__init__.py`; promotion candidate logged in `testprotocols/GAPS.md` for when a second consumer needs it | `23644f0` |

### Architectural improvements that landed alongside the fixes

- **Granularity correction**: `SdwanRouterDevice` narrowed from 7 → 6 attributes (netem moved out). Logged in `testprotocols/SPLITS.md` with the rationale.
- **Plugin-local Protocol pattern seeded**: `vitro_plugins/sdwan/sdwan_plugin/protocols/streaming.py` demonstrates the architecture's three-tier scope rule (plugin-local until promotion-by-second-consumer).
- **Step defs depend on archetypes, not concrete drivers**: `step_defs/sdwan_steps.py` now imports from `testprotocols.devices.*` rather than `sdwan_plugin.devices.*` — same plugin-independence payoff as sip-telephony (commit `53c5b6c`).
- **mypy + ruff clean**: step defs are clean under `mypy --strict`; full annotation pass landed in commit `183736d` (parameter types for `bf_context`, `device_manager`, `vitro_config`, regex captures, generator returns).

### Verification

```
ruff check / ruff format --check : All checks passed
mypy (default + --strict) on step defs : Success: no issues found
mypy on plugin                          : Success: no issues found
isinstance smoke (all 5 archetypes)     : True
unit tests                              : 90/90 pass
BDD scenarios                           : 11/13 pass (same as pre-fix baseline;
                                          2 pre-existing satellite/4g
                                          performance SLO breaches under
                                          impairment, unrelated to the
                                          structural fixes)
```

### Commit chain

```
testprotocols repo:
  19dda57  refactor(SdwanRouterDevice): drop netem requirement
  88fd46d  docs(GAPS): track StreamingServerDevice as plugin-local

vitro-bdd:proto:
  23644f0  fix(sdwan-digital-twin): drivers structurally satisfy device archetypes
  53c5b6c  refactor(step-defs): query device archetypes, not concrete drivers
  183736d  test(sdwan-digital-twin): annotate step-def parameter types
```

This file is preserved for historical context. No further action items remain for sdwan-digital-twin.
