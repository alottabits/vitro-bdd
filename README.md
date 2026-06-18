# Vitro BDD — Lean, Composable Test Automation Examples

This repository hosts end-to-end automation examples built on **Vitro**
and **testprotocols** (the CTRL artifact: capability + device protocols and
operations) — a lean, per-testbed plugin model that draws on a
framework-neutral pool of standardized contracts. Each example covers a single application domain
and ships as a fully autonomous testbed: docker-compose stack, configuration,
plugin code, BDD scenarios, and its own documentation, all in one tree.

Operations in `testoperations` (sibling package to `testprotocols`) are
deliberately framework-agnostic, so the same business logic can drive
pytest-bdd today, Robot Framework next, or any other runner without
modification.

Capturing requirements as Markdown use cases lets the organisation treat
documentation, tests, and reports with the same collaborative Git workflows as
code. With the standardized test interface in `testprotocols`, LLMs have a
clear reference to translate BDD scenario steps into executable code.

---

## Evolution from boardfarm-bdd

vitro-bdd is the next-generation companion to
[boardfarm-bdd](https://github.com/alottabits/boardfarm-bdd). The
collaborative process and five-layer architecture are unchanged; what differs
is how device drivers, templates, and operations are organised.

| | boardfarm-bdd | vitro-bdd |
|---|---|---|
| Plugins | One bundled monolith | One per testbed, lean |
| Templates | Monolithic (LAN, WAN, CPE…) | Domain-role, composed by namespace |
| Contract mechanism | ABC inheritance (Template base) | `typing.Protocol` (structural satisfaction; no ABC) |
| Common pool | `boardfarm3.use_cases` | `testprotocols` (CTRL: protocols + operations) |
| Device drivers | Multiple inheritance | Composition (capability impl per namespace) |

---

## Process Flow

The development and test workflow runs in five phases, organised in two
parallel tracks — a top track that builds the spec and contracts, and a
bottom track that synthesizes the product and runs the tests:

**Spec / contracts track**

1. **Collaborative Markdown Definition (CMD)** Define system behaviour with
   system-level use cases (`test_suites/system_use_cases/` inside each example).
2. **Test Automation Bridge (TAB)** Use AI, with a Human in the Loop, to
   generate BDD scenarios, automated step / keyword definitions, and unit
   tests from the system requirements.
3. **Common Test Resource Layer (CTRL)** Standardise the test interface API
   across testbed components via `testprotocols` (capability + device
   protocols) and `testoperations` (framework-agnostic composition functions).

**Synthesize / execute track**

4. **Curated Agentic Product Synthesis (CAPS)** Use AI, with a Human in
   the Loop, to develop product features based on the system requirements,
   with structural alignment to the `testprotocols` contracts.
5. **Automated Lab for Testing (ALT)** Run the generated BDD scenarios
   against real (or simulated) devices: pytest / robot drives the suite
   through a testframework bridge into the testbed orchestrator and the
   per-testbed device-driver implementations, against an
   environment-defined topology.

![Process Flow](./Excalidraw/development_and_release_process.svg)

Many thanks to Mike Vogel who inspired this requirements structure. See his
approach: [Agile Requirements Framework](https://globallyunique.github.io/agile-requirements-framework/).

The book *Writing Effective Use Cases* by Alistair Cockburn is also highly
recommended.

---

## Five-Layer Architecture

Tests follow the same five-layer architectural pattern regardless of runner:

<img src="./Excalidraw/software_architecture.svg" alt="Software Architecture" width="60%">

The layers, in order: L0 system use cases (Markdown) → L1 Gherkin features →
L2 step definitions → L3 operations → L4 protocols (capability + device).
L3 and L4 live in `testprotocols` (CTRL artifact, framework-neutral); L0–L2
live in each example. The per-testbed plugin's device drivers form the runtime
**Testbed Implementation** that structurally satisfies the L4 protocols
(see [`docs/architecture/architecture-overview.md`](docs/architecture/architecture-overview.md)).

---

## Domain Catalog

Examples are organised around the domain clusters of `testprotocols`. Each
domain owns a coherent set of action categories; examples populate them as
they are built.

### 1. Residential & Business Gateway (CPE) — [`examples/cpe-gateway/`](examples/cpe-gateway/)

The subscriber's primary connection point and local network management.
Target devices: DOCSIS modems, fiber ONTs, Wi-Fi routers, fixed-wireless
gateways. Action categories: CPE management (reboot, uptime, factory reset),
Wi-Fi controller (SSID, radio stats, client steering), LAN services (DHCP
server, NAT, firewall, port forwarding), TR-069 / ACS (connection requests,
RPC issuance, Inform handling).

The current example drives a **real Raspberry Pi 4 running prplOS** through its
serial console, provisioned at boot via TR-069 against a containerized ACS, and
connected to a containerized ISP simulator. It covers the firewall
default-deny posture, port-forward add/remove, LAN egress block, and
persistence across reboot. Uniquely, it ships the **same five scenarios as both
a pytest-bdd suite and a Robot Framework suite** — the architecture's
framework-portability promise demonstrated end-to-end, reusing the same
capability protocols, drivers, and operations unchanged.

### 2. Multimedia & Entertainment (Video) — *planned*

Content delivery and the end-user playback experience. Target devices:
set-top boxes, streaming sticks, smart-TV apps. Action categories: QoE
(streaming, conferencing, productivity), media control (channel change, trick
play, EPG navigation), conditional access (entitlement verification, DRM key
rotation).

### 3. Voice & Communications (Telephony) — [`examples/sip-telephony/`](examples/sip-telephony/)

Signaling and media for traditional and modern voice services. Target
devices: SIP phones, analog telephone adapters (ATA), mobile handsets.
Action categories: SIP phone (registration, invite, terminate), voice quality
(MOS scoring, jitter-buffer analysis), call features (waiting, three-way,
voicemail).

The current example is a Kamailio + RTPEngine SIP server with three pjsua
phones (phone1, phone2, phone3) on a single segment — no CPE/NAT. It covers
UC-SIP-01 "User Makes a One-Way Call" across six caller/callee permutations
and five exception scenarios. NAT traversal, voice quality (MOS), and call
features (hold, three-way, voicemail) remain *planned*.

### 4. Enterprise & Managed Services (SD-WAN) — [`examples/sdwan-digital-twin/`](examples/sdwan-digital-twin/)

Software-defined networking and business-critical path management. Target
devices: SD-WAN edges, virtual forwarders, cloud gateways. Action categories:
WAN edge (link up/down, active path retrieval, interface status), SLA monitor
(real-time latency, loss, jitter tracking), tunneling (IPsec / GRE
management).

The current example is a digital-twin testbed: a Linux SD-WAN router with FRR
+ StrongSwan, dual-WAN traffic controllers with netem impairment, a
Playwright-driven QoE client, HTTPS/HTTP3 application servers, and an IPsec
overlay.

### 5. Network Core & Infrastructure — *planned*

The transport and provisioning layers that support edge devices. Target
devices: BGP routers, DSLAMs, OLTs, CMTS. Action categories: provisioner
(service-flow activation, VLAN tagging), routing (BGP / OSPF peer management,
route-table validation), telemetry (NETCONF, SNMP, gRPC collection).

---

## Installation

Each example is fully autonomous and ships its own bring-up instructions.
At the top level you need:

- **Python 3.12** or newer
- **Docker** with the `compose` plugin
- The test packages in each example's virtualenv: `vitro` and `pytest-vitro`
  from PyPI, plus `testprotocols` / `testoperations` (see each example's
  README for the exact install sequence)

Refer to the README inside each example directory for the exact sequence
(testbed CA generation, docker compose bring-up, pytest invocation).

---

## Standards and Conventions

### Requirements

- **Use Case Format:** all use cases follow the project's use-case template;
  each example documents the version it targets.
- **Synchronisation:** use case documents, BDD scenarios, and
  implementations are kept in sync.
- **Guarantee Verification:** each test verifies Success Guarantees or
  Minimal Guarantees from its use case.

### Test Implementation

- **Single Source of Truth:** test logic resides in `testprotocols`
  (protocols + operations), not in framework-specific code and not in
  per-testbed plugins.
- **Type Hinting:** all device interactions use Python type hints against
  `testprotocols` capability and device protocols.
- **Assertion-Free Operations:** operations return facts and raise only on
  operational failures; pass/fail criteria live in step definitions.
- **Automatic Test Cleanup:** state-changing operations register their own
  teardown — cleanup runs automatically after each test in LIFO order.

---

## Contributing

Contributions are welcome. We use the
[Developer Certificate of Origin](https://developercertificate.org/) (DCO):
sign off every commit with `git commit -s`, and a check runs on each pull
request to confirm it. See [CONTRIBUTING.md](CONTRIBUTING.md) for the full
details and the per-example development workflow.
