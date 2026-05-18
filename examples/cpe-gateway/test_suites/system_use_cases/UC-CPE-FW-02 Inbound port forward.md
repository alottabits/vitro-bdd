# UC-CPE-FW-02 — Operator opens an inbound port forward

| Field | Value |
|---|---|
| **Use case ID** | UC-CPE-FW-02 |
| **Primary actor** | Operator (CPE administrator) |
| **Scope** | Single CPE under test |
| **Level** | User goal |
| **Status** | Implemented (UCI channel only; TR-069 channel deferred per scope addendum 2026-05-18 — image lacks tr181-firewall) |

## Goal

Verify that an operator can punch a hole through the default-deny posture by adding a port-forward (DNAT) rule, and can withdraw it cleanly so the original baseline is restored. This proves the firewall is *configurable*, not just default-deny.

## Stakeholders & interests

- **Subscriber** — wants to be able to expose a specific LAN service (game server, IoT bridge, NAS) on demand.
- **Operator** — needs the add/remove cycle to be transactional: state changes when committed, exactly once.
- **Auditor** — wants exact provenance: which rule was added, when, by which channel.

## Preconditions

- The CPE is in its factory-default firewall state (UC-CPE-FW-01 baseline).
- A LAN host runs an HTTP service on port 80.
- A WAN-side client can reach the CPE's WAN IP at the network layer.

## Trigger

Operator decides to expose a LAN service on the WAN IP via TCP port 80.

## Main success scenario

1. The operator adds a port-forward rule "lan_http" mapping the CPE's WAN port 80 to the LAN host's port 80, using the UCI channel.
2. The rule appears in the CPE's UCI `redirect` section list.
3. A WAN client now reaches the LAN HTTP service via the CPE's WAN IP.
4. The operator removes the "lan_http" rule.
5. A WAN client can no longer reach the LAN service — baseline default-deny is restored.

## Success guarantees

- The port-forward takes effect within `fw4 reload` time after `uci commit firewall`.
- After removal, the LAN service is no longer reachable from the WAN.
- The rule is observable on the CPE (read-back of `uci show firewall` reflects what was applied).

## Failure extensions

- **2a.** The rule doesn't appear in `uci show firewall` → UCI commit failed; investigate `uci commit firewall` output.
- **3a.** WAN→LAN reach fails after rule add → likely `fw4 reload` didn't pick up the new redirect; check that the test waited long enough between commit and probe, OR that the zone definitions in the rule (src=wan, dest=lan) match the prplOS image's actual zone names.
- **5a.** WAN→LAN reach still succeeds after rule removal → `uci delete` didn't take, or `fw4 reload` didn't run; same diagnostic path as 3a.

## Out of scope

- TR-069 channel for the same operation — deferred. The prplOS build on the testbed RPi doesn't expose the `Device.Firewall.*` data model (no `tr181-firewall` package installed). Re-enable as a Scenario Outline `Examples:` row when the image is rebuilt with the missing TR-181 plugins.

## Traceability

| Layer | Artifact |
|---|---|
| L1 — Feature | `test_suites/pytest_fw/features/UC-CPE-FW-02 Inbound port forward.feature` |
| L2 — Step defs | `test_suites/pytest_fw/step_defs/firewall_steps.py` (Phase 8 Task 34) |
| L3 — Operations | n/a (scenario uses the Firewall Protocol surface directly) |
| L4 — Protocols | `testprotocols.firewall.Firewall.add_port_mapping/list_port_mappings/remove_port_mapping`, `testprotocols.models.firewall.PortMapping` |
| Driver | `cpe_plugin.devices.impls.uci.UciFirewall` (UCI `redirect` sections over picocom serial) |
