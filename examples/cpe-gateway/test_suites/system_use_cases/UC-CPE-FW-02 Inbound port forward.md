# Use Case: Operator opens an inbound port forward

| Field | Value |
| --- | --- |
| ID | UC-CPE-FW-02 |
| Status | Implemented |
| Author(s) | rjvisser |
| Date | 2026-05-19 |
| Test specifications | see [Traceability](#traceability) |

## Goal

Verify that an operator can punch a hole through the default-deny posture by adding a port-forward (DNAT) rule, and can withdraw it cleanly so the original baseline is restored. The rule must do exactly what it says: open the requested port pair and nothing else, and leave LAN→WAN egress untouched. This proves the firewall is *configurable*, not just default-deny.

## Scope

The CPE acting as the LAN/WAN security boundary, exercised via its UCI configuration channel. Bounded to a single TCP port-forward rule and a single HTTP service. No protocol-helper behaviour, no IPv6, no multi-rule conflict resolution.

## Primary Actor

Operator (the CPE administrator applying configuration via the UCI channel).

## Stakeholders

| Stakeholder | Interest |
| --- | --- |
| Subscriber | Wants to expose a specific LAN service (NAS, game server, IoT bridge) on the WAN on demand, without losing the LAN's outbound internet access. |
| Operator | Needs the add/remove cycle to be transactional: state changes when committed, exactly once. |
| Auditor | Wants exact provenance: which rule was added, when, via which channel. |

## Level

User-goal.

## Preconditions

- The CPE is in its factory-default firewall state (UC-CPE-FW-01 baseline).
- A LAN server runs an HTTP service on port 80.
- A WAN-side server runs an HTTP service on port 80 (egress destination).
- A WAN-side client can reach the CPE's WAN IP at the network layer.

## Minimal Guarantees

- The CPE remains responsive on its serial console throughout the add/remove cycle.
- The LAN server's outbound traffic to the WAN is not interrupted by the rule add or remove.

## Success Guarantees

- The port-forward takes effect within `fw4 reload` time after `uci commit firewall`.
- After removal, the LAN service is no longer reachable from the WAN — the default-deny baseline is restored.
- LAN→WAN egress to an unrelated WAN destination is unaffected by either the rule add or remove.

## Trigger

Operator decides to expose a LAN service on the WAN IP via TCP port 80.

## Main Success Scenario

1. The operator adds a port-forward rule "lan_http" mapping the CPE's WAN port 80 to the LAN server's port 80.
2. A WAN-side client reaches the LAN HTTP service via the CPE's WAN IP.
3. The LAN server can still issue an HTTP GET to the WAN server — egress is unaffected.
4. The operator removes the "lan_http" rule.
5. A WAN-side client can no longer reach the LAN service — baseline default-deny is restored.
6. The LAN server can still issue an HTTP GET to the WAN server — egress is unaffected.

## Extensions

- **1a.** The operator forwards a different external port than the LAN service listens on (use-case goal of "expose the LAN service" is not met, but the firewall behaves correctly by not opening a port the operator did not ask for):
  1. The operator adds a port-forward rule mapping a WAN port other than 80 (e.g. 8080) to the LAN server's port 80.
  2. A WAN-side client probes the CPE's WAN IP on port 80 (the port a subscriber would expect to use to reach the LAN service).
  3. The probe is denied — there is no matching redirect for WAN port 80. Resume at step 4 of the Main Success Scenario to remove the misconfigured rule.

## Technology and Data Variations

| Step | Variation | Impact |
| --- | --- | --- |
| 1   | Forwarded protocol (TCP / UDP / both)             | UC asserts on TCP/80; UCI redirect supports per-protocol or `tcpudp`. |
| 1   | External port ≠ internal port                     | UC asserts on 80→80; UCI redirect supports asymmetric mapping. |
| 1   | Internal host specified by IP vs hostname         | UC uses IP (LAN server's DHCP-assigned address); hostname resolution is out of scope for v1. |

## Traceability

| Artifact | pytest-bdd |
| --- | --- |
| Test specification | `test_suites/pytest_fw/features/UC-CPE-FW-02 Inbound port forward.feature` |
| Step / keyword impl | `test_suites/pytest_fw/step_defs/firewall_steps.py` |
| Use case code | n/a — scenario uses the `Firewall` Protocol surface (`add_port_mapping` / `remove_port_mapping`) plus raw `execute_command` for the WAN→LAN and LAN→WAN probes. |
