# UC-CPE-FW-01 — Default WAN-LAN deny posture

| Field | Value |
|---|---|
| **Use case ID** | UC-CPE-FW-01 |
| **Primary actor** | CPE deployment baseline |
| **Scope** | Single CPE under test |
| **Level** | User goal |
| **Status** | Implemented (console-only scope; see plan addendum 2026-05-18) |

## Goal

Verify that a freshly-provisioned CPE denies unsolicited WAN-originated traffic to LAN hosts by default, while LAN-originated egress to the WAN remains unaffected. This is the security baseline a residential gateway must guarantee out of the box, regardless of operator configuration.

## Stakeholders & interests

- **Subscriber** — wants LAN hosts shielded from internet exposure without configuring anything.
- **Operator** — needs the baseline to be sane so support calls about "I'm getting probed on port X" are escapable.
- **Security auditor** — needs evidence the default-deny posture is real, not just claimed.

## Preconditions

- The CPE is provisioned and in its factory-default firewall state (no operator-added rules, no port forwards).
- A LAN host is online behind the CPE and is reachable on its LAN segment.
- A WAN-side host is online and routable to the CPE's WAN IP.

## Trigger

A test session that exercises the baseline posture against the running testbed.

## Main success scenario

1. The LAN host runs an HTTP service on port 80.
2. A WAN-side client probes the CPE's WAN IP on port 80.
3. The probe times out or is refused — the CPE drops/rejects the connection without translating it into the LAN.
4. The LAN host issues an HTTP GET to a WAN server.
5. The WAN server returns 200 OK — egress is unaffected.

## Success guarantees

- Inbound WAN-to-LAN traffic on port 80 is denied at the CPE without any operator-applied rule.
- Outbound LAN-to-WAN traffic on port 80 succeeds; the default policy doesn't accidentally also block egress.

## Failure extensions

- **3a.** The WAN probe returns 200 — the CPE has a stale port forward, a broken default-deny, or a misconfigured NAT. Either condition is a regression; fail the scenario.
- **5a.** The LAN HTTP GET fails — egress is broken (likely DNS, default-gateway, or NAT-out problem on the CPE). Fail the scenario; investigate before re-running anything else.

## Traceability

| Layer | Artifact |
|---|---|
| L1 — Feature | `test_suites/pytest_fw/features/UC-CPE-FW-01 Default WAN-LAN deny posture.feature` |
| L2 — Step defs | `test_suites/pytest_fw/step_defs/firewall_steps.py` (Phase 8 Task 33) |
| L3 — Operations | n/a (scenario uses raw CPE/LAN/WAN execute_command) |
| L4 — Protocols | `testprotocols.firewall.PacketFilter`, `testprotocols.devices.cpe.CpeDevice` |
| Driver | `cpe_plugin.devices.rpi_prplos_cpe.RpiPrplosCpe` (UCI firewall over picocom serial) |
