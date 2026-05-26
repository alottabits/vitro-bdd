# prplOS TR-181 capability probe — 2026-05-18

| | |
|---|---|
| CPE | Raspberry Pi 4, ID `00E04C-RPi4prplOS-1000000045048244` |
| prplOS | 4.0.3 (OpenWrt-based; BusyBox 1.36.1 from 2025-12-23 12:53 UTC) |
| Software version (per CWMP) | `r0+25295-f0797dde19` |
| CWMP client | iCWMPD (iopsys); `amd_version=5`, periodic_inform=300s, bind port 7547 |
| Connection-request URL | `http://10.1.1.21:7547/` |
| ACS | GenieACS `1.2.9+20230403190727` from `boardfarm-bdd/raikou/docker-compose-openwrt.yaml`, NBI on 172.25.1.40:7557 |

## How the probe was run

1. Brought up the boardfarm-bdd cpe-physical testbed (`raikou-net mongo acs router wan dhcp lan`).
2. Confirmed CPE Inform on Boot + periodic at 300s intervals.
3. Tried `refreshObject Device` via the NBI; GenieACS issued GPN then GPVs to walk the tree until it tripped its safety limit (`too_many_commits`, ~18 commit iterations).
4. Cross-checked by reboot — the CPE re-registered with only the boot-Inform subtrees.
5. Validated locally via `ubus -v list tr069`, `opkg list-installed | grep tr181`, `/etc/config/cwmp`.

`/etc/config/cwmp` and `ubus -v list tr069` output captured in session notes; see `boardfarm-bdd/docs/examples/cpe-physical/prplos-rpi-implementation.md` for testbed wiring.

## Roots present

The CPE's GPN `Device` response (after `refreshObject Device`) returns these 9 immediate children, total ~320 leaf parameters across all subtrees:

| TR-181 root | Status | Notes |
|---|---|---|
| `Device.DeviceInfo.` | ✅ Present | manufacturer, model, serial, software version, etc. |
| `Device.ManagementServer.` | ✅ Present | CWMP config — periodic inform, ACS URL, connection-request URL, NATDetected |
| `Device.RootDataModelVersion` | ✅ Present | TR-181 model version leaf |
| `Device.MQTT.` | ✅ Present | TR-181 §10 — MQTT clients/subscriptions |
| `Device.STOMP.` | ✅ Present | TR-181 §11 — STOMP messaging |
| `Device.XMPP.` | ✅ Present | TR-181 §12 — XMPP connections |
| `Device.Schedules.` | ✅ Present | TR-181 — scheduled actions |
| `Device.Security.` | ✅ Present | TR-181 — certificate store, TLS bookkeeping |
| `Device.USPAgent.` | ✅ Present | TR-369 (USP) agent — the CWMP/USP hybrid bookkeeping |

## Roots ABSENT

These were probed and confirmed not exposed:

| TR-181 root | Status |
|---|---|
| `Device.Firewall.` | ❌ Absent — not in GPN Device response |
| `Device.Firewall.Chain.` | ❌ Absent |
| `Device.Firewall.Chain.{i}.Rule.{i}.` | ❌ Absent |
| `Device.NAT.PortMapping.` | ❌ Absent — `Device.NAT` itself not exposed (`Device.ManagementServer.NATDetected` is the only "NAT" leaf in the tree) |
| `Device.IP.` | ❌ Absent |
| `Device.WiFi.` | ❌ Absent |
| `Device.X_PRPL_*` | ❌ Absent (no vendor extensions visible) |

## Root cause

prplOS 4.0.3 on this RPi has iCWMPD installed, but **no `tr181-firewall`, `tr181-nat`, `tr181-ip-*`, or `tr181-wifi-*` ambiorix data-model packages** present in `opkg list-installed`. The CWMP daemon only surfaces the data-model objects whose ambiorix bus providers are registered at boot. Without those plugin packages, the corresponding TR-181 subtrees never appear on the CWMP wire — independent of any operator/admin configuration of the firewall via UCI/`fw4` (which works fine, just not visible via TR-069).

This is a **build-time decision** of the prplOS image, not a config knob. Adding the missing subtrees requires either installing the relevant data-model packages (if available in the configured opkg feed) or rebuilding prplOS with the relevant tr181-* packages selected.

## Implications for the cpe-gateway example

| Affected plan area | Impact |
|---|---|
| Phase 4 — `Tr069Firewall` impl (Tasks 21–23) | Not implementable against this image. Every Tr069Firewall method needs `Device.Firewall.*` or `Device.NAT.PortMapping.*`; none exist. |
| Phase 7 — UC-CPE-FW-02 (`tr069` channel) | Cannot drive port forwards via TR-069 on this CPE. The `uci` channel scenario stays viable. |
| Phase 7 — UC-CPE-FW-03 (`tr069` channel) | Same — egress block via TR-069 needs `Device.Firewall.Chain.{i}.Rule.{i}` and is not implementable. |
| Phase 7 — UC-CPE-FW-04 (cross-channel parity) | The parity story breaks — there is only one channel available against this image. Reduces to a single-channel `uci` regression test, which removes most of the UC's value. |
| Phase 7 — UC-CPE-FW-05 (reboot persistence via TR-069) | The TR-069 Reboot RPC is implementable (it lives on the CWMP daemon itself, not on a data-model plugin), so this UC remains viable. |
| Phase 7 — UC-CPE-FW-01 (default WAN-LAN deny posture) | No TR-069 dependency; fully viable. |

See `tr181-path-mapping.md` (Task 4) for the per-method decisions that flow from this probe.
