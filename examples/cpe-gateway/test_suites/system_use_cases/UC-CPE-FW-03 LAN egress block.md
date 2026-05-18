# UC-CPE-FW-03 — Admin blocks LAN client egress to a specific destination

| Field | Value |
|---|---|
| **Use case ID** | UC-CPE-FW-03 |
| **Primary actor** | Administrator (parental controls / network policy operator) |
| **Scope** | Single CPE under test |
| **Level** | User goal |
| **Status** | Implemented (UCI channel only; TR-069 channel deferred per scope addendum 2026-05-18) |

## Goal

Verify that an administrator can prevent a specific LAN host from reaching a specific WAN destination, while leaving the rest of that LAN host's outbound traffic untouched. This is the building block for parental-controls / acceptable-use / quarantine policies.

## Stakeholders & interests

- **Administrator** — wants targeted, surgical egress policy: block exactly what should be blocked, nothing else.
- **Subscriber (other LAN hosts)** — want their traffic uninterrupted by another host's policy.
- **Auditor** — wants the rule reflected in the firewall config readback exactly as applied (no silent mangling).

## Preconditions

- The CPE is in its factory-default firewall state.
- One LAN host can reach two distinct WAN destinations: "wan_blocked" (the one the admin will block) and "wan_other" (the control, should remain reachable).

## Trigger

Administrator decides to block the LAN host's access to a specific WAN destination.

## Main success scenario

1. The admin adds an egress-deny rule for the LAN host targeting `wan_blocked`, using the UCI channel.
2. The rule is observable on the CPE via `uci show firewall`.
3. The LAN host can no longer reach `wan_blocked`.
4. The LAN host can still reach `wan_other` — the rule is precise, not a blanket block.
5. The admin removes the rule.
6. The LAN host can reach `wan_blocked` again.

## Success guarantees

- The block takes effect after `fw4 reload` (no per-flow state mangling required — fresh connections are blocked).
- The control destination remains reachable throughout.
- After removal, the original posture is restored.

## Failure extensions

- **3a.** LAN can still reach `wan_blocked` after rule add → likely rule order (UCI evaluates in section-declaration order; ours got out-ordered by an `accept` rule), or zone mismatch (lan→wan vs lan→any).
- **4a.** LAN can't reach `wan_other` (the control) → the rule is too broad. Inspect `uci show firewall` for missing `dest_ip` field or wildcard misuse.

## Out of scope

- TR-069 channel for the same operation — deferred (same reason as UC-CPE-FW-02: prplOS image lacks `tr181-firewall`).
- Multi-host blocking, time-of-day rules, application/category-level blocking — out of scope for the v1 example.

## Implementation note: two-destination simulation

The current testbed has a single WAN container — both `wan_blocked` and `wan_other` resolve to the same destination IP today. The step defs differentiate them by name only; the underlying TCP target is identical. To make this UC's "still reachable on the control" assertion meaningful in CI rather than tautological, the WAN container should be split into two (or the same container should bind two distinct IPs and the step defs should use those). Documented in `firewall_steps.py` step `two_wan_destinations` for future hardening.

## Traceability

| Layer | Artifact |
|---|---|
| L1 — Feature | `test_suites/pytest_fw/features/UC-CPE-FW-03 LAN egress block.feature` |
| L2 — Step defs | `test_suites/pytest_fw/step_defs/firewall_steps.py` (Phase 8 Task 35) |
| L4 — Protocols | `testprotocols.firewall.PacketFilter.add_rule/list_rules/remove_rule`, `testprotocols.models.firewall.FirewallRule` |
| Driver | `cpe_plugin.devices.impls.uci.UciFirewall` (UCI `rule` sections over picocom serial) |
