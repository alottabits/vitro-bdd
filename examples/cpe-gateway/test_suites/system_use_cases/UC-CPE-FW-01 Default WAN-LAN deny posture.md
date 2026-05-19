# Use Case: Default WAN→LAN deny posture

| Field | Value |
| --- | --- |
| ID | UC-CPE-FW-01 |
| Status | Implemented |
| Author(s) | rjvisser |
| Date | 2026-05-19 |
| Test specifications | see [Traceability](#traceability) |

## Goal

Verify that a freshly-provisioned CPE denies unsolicited WAN-originated traffic to LAN hosts by default, while LAN-originated egress to the WAN remains unaffected. This is the security baseline a residential gateway must guarantee out of the box, regardless of operator configuration.

## Scope

The CPE acting as the LAN/WAN security boundary. Bounded to layer-3/4 IPv4 reachability between a single WAN-side probe and a single LAN-side HTTP service. No NAT-helper behavior, no IPv6, no application-layer inspection, no multi-LAN-segment routing.

## Primary Actor

CPE deployment baseline (no human operator action — the actor is the as-shipped firewall configuration).

## Stakeholders

| Stakeholder | Interest |
| --- | --- |
| Subscriber | LAN hosts shielded from internet exposure without configuring anything. |
| Operator | Sane out-of-the-box posture so support calls about "I'm being probed on port X" are escapable. |
| Security auditor | Evidence that the default-deny posture is real, not just claimed. |

## Level

User-goal.

## Preconditions

- The CPE is provisioned and in its factory-default firewall state (no operator-added rules, no port forwards).
- A LAN host is online behind the CPE and is reachable on its LAN segment.
- A WAN-side host is online and routable to the CPE's WAN IP.

## Minimal Guarantees

- The CPE remains responsive on its serial console regardless of probe outcome.
- Existing LAN-side state (DHCP leases, LAN-internal traffic) is not affected by the probes.

## Success Guarantees

- Inbound WAN→LAN traffic on port 80 is denied at the CPE without any operator-applied rule.
- Outbound LAN→WAN traffic on port 80 succeeds; the default policy doesn't accidentally also block egress.

## Trigger

A test session that exercises the baseline posture against the running testbed.

## Main Success Scenario

1. The LAN host runs an HTTP service on port 80.
2. A WAN-side client probes the CPE's WAN IP on port 80.
3. The CPE denies the connection — it does not translate into the LAN.
4. The LAN host issues an HTTP GET to a WAN server.
5. The WAN server returns 200 OK — egress is unaffected.

## Extensions

-

## Technology and Data Variations

| Step | Variation | Impact |
| --- | --- | --- |
| 2   | Probe protocol (TCP/UDP/ICMP)                       | Default deny applies across L4 protocols; only TCP/80 is exercised in v1. |
| 2   | Probe target port (any unsolicited WAN-originated)  | UC asserts on port 80; behavior is expected to be identical for any other unforwarded port. |
| 4   | LAN→WAN egress L7 protocol (HTTP/DNS/...)           | UC asserts on HTTP/80; default policy is inbound-only, so any egress protocol should pass. |

## Traceability

| Artifact | pytest-bdd |
| --- | --- |
| Test specification | `test_suites/pytest_fw/features/UC-CPE-FW-01 Default WAN-LAN deny posture.feature` |
| Step / keyword impl | `test_suites/pytest_fw/step_defs/firewall_steps.py` |
| Use case code | n/a — scenario uses raw CPE/LAN/WAN `execute_command` plus the `Firewall` Protocol surface directly. |
