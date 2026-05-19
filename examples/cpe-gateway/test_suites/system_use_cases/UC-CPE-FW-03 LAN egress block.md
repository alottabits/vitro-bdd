# Use Case: Admin blocks LAN client egress to a specific WAN destination

| Field | Value |
| --- | --- |
| ID | UC-CPE-FW-03 |
| Status | Implemented |
| Author(s) | rjvisser |
| Date | 2026-05-19 |
| Test specifications | see [Traceability](#traceability) |

## Goal

Verify that an administrator can prevent a specific LAN host from reaching a specific WAN destination, while leaving the rest of that LAN host's outbound traffic untouched. This is the building block for parental-controls, acceptable-use, and quarantine policies.

## Scope

The CPE acting as the LAN/WAN security boundary, exercised via its UCI configuration channel. Bounded to a single egress-deny rule scoped to one source IP and one destination IP, tested by HTTP/80 reachability. No time-of-day rules, no application/category-level filtering, no per-user policy.

## Primary Actor

Administrator (parental-controls / network-policy operator applying configuration via the UCI channel).

## Stakeholders

| Stakeholder | Interest |
| --- | --- |
| Administrator | Targeted, surgical egress policy: block exactly what should be blocked, nothing else. |
| Subscriber (other LAN hosts) | Wants their traffic uninterrupted by another host's policy. |
| Auditor | Wants the rule reflected in the firewall config readback exactly as applied (no silent mangling). |

## Level

User-goal.

## Preconditions

- The CPE is in its factory-default firewall state.
- One LAN host has reachability to two distinct WAN destinations: one the admin will block, one the control that should remain reachable.

## Minimal Guarantees

- The CPE remains responsive on its serial console throughout the add/remove cycle.
- The control destination's reachability is unaffected by the rule add or remove on the blocked destination.
- Other LAN hosts (if any) are unaffected — the rule is scoped to a single source IP.

## Success Guarantees

- The block takes effect after `fw4 reload` (fresh connections to the blocked destination are denied).
- The control destination remains reachable throughout.
- After removal, the original posture is restored — the blocked destination becomes reachable again.

## Trigger

Administrator decides to block one LAN host's access to a specific WAN destination.

## Main Success Scenario

1. The admin adds an egress-deny rule for the LAN host targeting the blocked WAN destination.
2. The rule is observable on the CPE via `uci show firewall`.
3. The LAN host can no longer reach the blocked WAN destination.
4. The LAN host can still reach the control WAN destination — the rule is precise, not a blanket block.
5. The admin removes the rule.
6. The LAN host can reach the previously-blocked WAN destination again.

## Extensions

-

## Technology and Data Variations

| Step | Variation | Impact |
| --- | --- | --- |
| 1   | Match by source IP vs source MAC vs source zone     | UC asserts source-IP match; UCI rule supports all three. |
| 1   | Match destination by IP vs domain vs IP range       | UC asserts single destination IP; UCI supports `dest_ip` ranges and (with dnsmasq) domain-based matches. |
| 1   | Block protocol (TCP / UDP / any)                    | UC asserts on `proto=any`; UCI supports per-protocol scoping. |

## Traceability

| Artifact | pytest-bdd |
| --- | --- |
| Test specification | `test_suites/pytest_fw/features/UC-CPE-FW-03 LAN egress block.feature` |
| Step / keyword impl | `test_suites/pytest_fw/step_defs/firewall_steps.py` |
| Use case code | n/a — scenario uses the `PacketFilter` Protocol surface (`add_rule` / `list_rules` / `remove_rule`) plus raw `execute_command` for the LAN-to-WAN reachability probes. |
