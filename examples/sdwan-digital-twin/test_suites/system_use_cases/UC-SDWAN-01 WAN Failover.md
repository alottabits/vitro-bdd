# Use Case: WAN Failover Maintains Application Continuity

| Field | Value |
| --- | --- |
| ID | UC-SDWAN-01 |
| Status | Approved |
| Author(s) | |
| Date | |
| Test specifications | see [Traceability](#traceability) |

## Goal

When the primary WAN link fails, the SD-WAN appliance automatically detects the failure and fails over to a backup WAN link, maintaining application continuity for the end user throughout the transition.

## Scope

The SD-WAN appliance with dual WAN connectivity and the LAN-side user's application session. The appliance, its WAN links, and the application delivery path form the system under consideration.

## Primary Actor

Remote Worker (end user accessing applications through the SD-WAN appliance)

## Stakeholders

| Stakeholder | Interest |
| --- | --- |
| Remote Worker | Expects uninterrupted application access during WAN events |
| Network Operations | Needs confidence that failover is automatic and convergence is fast |
| Application Owner | Requires SLA compliance even during link failures |
| SD-WAN Appliance | Must detect failure and converge to backup path |

## Level

User-goal

## Preconditions

1. The SD-WAN appliance is operational with two WAN links (WAN1 and WAN2) in UP state.
2. WAN1 is the primary (preferred) path with a lower routing metric than WAN2.
3. Application services are reachable from the LAN side via both WAN paths through the appliance.
4. The remote worker has an active application session through the appliance.
5. Baseline network conditions are nominal (minimal latency, no packet loss on either link).

## Minimal Guarantees

- The SD-WAN appliance does not enter an indeterminate routing state (both links down, routing loop, or split-brain).
- After recovery of a failed link, both WAN links return to UP state and the appliance resumes its baseline routing configuration.
- The remote worker's traffic is never silently black-holed; it is either forwarded via an available link or the connection fails explicitly.

## Success Guarantees

1. When WAN1 fails, the appliance detects the failure and switches forwarding to WAN2 within the convergence SLO (< 1000 ms).
2. After failover, WAN2 is the active forwarding path for LAN-to-WAN traffic.
3. The remote worker's application session remains functional after failover within the continuity SLO for the application type.
4. When WAN1 recovers, the appliance fails back to WAN1 as the preferred path.
5. After failback, WAN1 is again the active forwarding path.
6. The remote worker's application session remains functional after failback within the continuity SLO for the application type.

## Trigger

The primary WAN link (WAN1) experiences a complete link failure (blackout).

## Main Success Scenario

1. Network operations verifies that both WAN links are in UP state.
2. Network operations verifies that WAN1 is the active forwarding path.
3. The remote worker starts an application session through the appliance.
4. The remote worker confirms the application is responsive.
5. WAN1 experiences a complete link failure (100% packet loss).
6. The appliance detects the WAN1 failure and converges routing to WAN2 within the convergence SLO.
7. Network operations verifies that WAN2 is now the active forwarding path.
8. The remote worker confirms the application session remains functional within the continuity SLO.
9. WAN1 recovers and returns to healthy state.
10. The appliance detects WAN1 recovery and fails back to WAN1 as the preferred path.
11. Network operations verifies that WAN1 is again the active forwarding path.
12. The remote worker confirms the application session remains functional within the continuity SLO.
13. Network operations verifies that both WAN links are in UP state.

## Extensions

- **5.a Degradation Instead of Blackout (Quality-Triggered Failover)**:

  1. WAN1 experiences degraded conditions (elevated latency, jitter, and packet loss consistent with a congested or unstable link).
  2. The appliance detects that WAN1 quality has dropped below the configured SLA threshold and steers traffic to WAN2.
  3. Network operations verifies that WAN2 is the active forwarding path.
  4. The remote worker confirms the application session remains functional within the continuity SLO.
  5. Continue from step 9 of the main scenario.


## Technology and Data Variations

### Failure Mode Variations

| Variation | WAN1 Condition | Detection Mechanism | Expected Convergence |
|-----------|---------------|---------------------|---------------------|
| **Blackout** | 100% packet loss | BFD / SLA probe timeout | < 1000 ms |
| **Brownout (congested link)** | Elevated latency (~80 ms), jitter (~30 ms), ~1% loss | SLA threshold breach | Appliance-dependent |
| **Brownout (high-latency link)** | Very high latency (~600 ms), ~2% loss | SLA threshold breach | Appliance-dependent |

### Failover Symmetry Variations

| Variation | Failed Link | Failover Target | Description |
|-----------|------------|-----------------|-------------|
| **WAN1 → WAN2** | WAN1 | WAN2 | Primary fails, backup takes over |
| **WAN2 → WAN1** | WAN2 | WAN1 | Backup fails, primary retains traffic |

### Application Type Variations

| Application Type | Continuity SLO After Failover |
|-----------------|-------------------------------|
| **Productivity (HTTP/HTTPS)** | TTFB < 200 ms, page load < 2500 ms |
| **Streaming video** | No rebuffering event, stream quality recovers within 5 s |
| **Video conferencing** | No call drop, audio/video recovers within 2 s |

## Traceability

| Artifact | pytest-bdd | Robot Framework |
| --- | --- | --- |
| Test specification | `test_suites/pytest_fw/features/WAN Failover Maintains Application Continuity.feature` | *planned* |
| Step / keyword impl | `test_suites/pytest_fw/step_defs/sdwan_steps.py` | *planned* |
| Business-logic / delegation | Step defs call protocols directly on devices that satisfy `testprotocols.devices.sdwan.SdwanRouterDevice` (driving `routing`, `netem_controller`, `qoe_browser`) and `testprotocols.devices.client.QoeClientDevice`; models in `testprotocols.models.qoe`, `testprotocols.models.impairment`, `testprotocols.models.traffic`. `testoperations.sdwan.measure_failover_convergence` is available for reuse but not yet wired in. | *planned* |

## Related Information

- Sub-second failure detection is typically achieved via BFD (Bidirectional Forwarding Detection) echo mode or SLA-probe-based monitoring, depending on the appliance implementation.
- Failback behaviour (automatic vs. manual) may vary by appliance configuration and vendor policy.
- For system topology and addressing, see `docs/SDWAN_Testbed_Configuration.md`.
