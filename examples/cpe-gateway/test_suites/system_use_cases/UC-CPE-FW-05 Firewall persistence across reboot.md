# Use Case: Firewall rules persist across reboot

| Field | Value |
| --- | --- |
| ID | UC-CPE-FW-05 |
| Status | Implemented |
| Author(s) | rjvisser |
| Date | 2026-05-19 |
| Test specifications | see [Traceability](#traceability) |

## Goal

Verify that operator-added firewall configuration survives a CPE reboot. Subscribers and operators depend on the gateway's policy being durable: a power blip, a remote restart, or a scheduled maintenance window must not silently revert exposed services to the default-closed posture.

## Scope

The CPE acting as the LAN/WAN security boundary, exercised via its UCI configuration channel and rebooted via its serial console. Bounded to a single port-forward rule and the recovery-SLO window. No multi-rule preservation, no factory-reset semantics, no firmware-upgrade persistence.

## Primary Actor

Operator (the CPE administrator applying configuration and triggering the reboot via the console).

## Stakeholders

| Stakeholder | Interest |
| --- | --- |
| Operator | Confidence that yesterday's configuration is still in effect after this morning's reboot, without re-applying it. |
| Subscriber | Exposed services (NAS, doorbell, game server) keep working through restarts. |
| Auditor | Wants firewall state to be persistent, not ephemeral — audit trails depend on it. |

## Level

User-goal.

## Preconditions

- The CPE is in its factory-default firewall state.
- A LAN server runs an HTTP service on port 80.
- A WAN-side server runs an HTTP service on port 80 (egress destination).
- The CPE returns to a serial-console-responsive state within the recovery SLO after a `reboot` command.

## Minimal Guarantees

- The CPE eventually returns to service after the reboot — within the SLO or with a timeout that fails the scenario explicitly (no silent hang).
- LAN-side state preserved across reboot follows whatever the CPE's own persistence model is — the test does not require LAN traffic to survive the reboot window itself.

## Success Guarantees

- The data-plane behaviour matches before and after the reboot: the WAN→LAN HTTP probe succeeds both times.
- LAN→WAN egress to an unrelated WAN destination is unaffected by the reboot — general working state survives, not just the operator-added rule.
- Recovery completes within the SLO (120 seconds — defensible upper bound for a fresh prplOS boot on RPi 4; empirical baselines land at ~30–60s).

## Trigger

Operator adds a port forward, then the CPE reboots (planned maintenance, power cycle, or operator-initiated `reboot`).

## Main Success Scenario

1. The operator adds a port-forward rule "lan_http" mapping the CPE's WAN port 80 to the LAN server's port 80.
2. A WAN-side client confirms the LAN service is reachable via the CPE's WAN IP.
3. The LAN server can issue an HTTP GET to the WAN server — egress works.
4. The operator reboots the CPE.
5. The CPE returns to service within the recovery SLO.
6. A WAN-side client can still reach the LAN service via the CPE's WAN IP.
7. The LAN server can still issue an HTTP GET to the WAN server — egress still works.

## Extensions

-

## Technology and Data Variations

| Step | Variation                                         | Impact                                                                                                        |
| ---- | ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| 4    | Reboot trigger (console vs power-cycle vs TR-069) | UC asserts on console-issued reboot; persistence semantics are expected to be identical across triggers.      |
| 5    | Recovery SLO numeric value                        | UC asserts 120s; the right number for any given build depends on prplOS boot duration on the target hardware. |

## Traceability

| Artifact | pytest-bdd |
| --- | --- |
| Test specification | `test_suites/pytest_fw/features/UC-CPE-FW-05 Firewall persistence across reboot.feature` |
| Step / keyword impl | `test_suites/pytest_fw/step_defs/reboot_steps.py` (+ `firewall_steps.py` for the add/observe steps) |
| Use case code | n/a — the reboot is a direct `cpe.execute_command("reboot")` plus a poll for the login prompt on the serial console; the firewall add/observe steps use the `Firewall` Protocol surface. |
