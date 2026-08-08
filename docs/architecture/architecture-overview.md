# Architecture Overview — vitro-bdd

| Field | Value |
| --- | --- |
| Status | Draft |
| Author(s) | rjvisser |
| Date | 2026-05-21 |
| Stakeholders | Test developers, framework contributors, AI agents authoring tests |

vitro-bdd is the example cookbook for **vitro**-based test automation. It demonstrates how to compose a portable, framework-neutral test stack from four moving parts: **vitro** (testbed orchestration), **pytest-vitro** or **robotframework-vitro** (test-framework bridges), **testprotocols** (capability + device contracts as `typing.Protocol`, with `testoperations` as the framework-agnostic composition layer), and **per-testbed plugins** that contribute concrete device drivers. Each example under `examples/<name>/` is a self-contained testbed — system use cases, BDD scenarios, plugin code, and a docker-compose stack.

## 1. Introduction and Goals

### Requirements Overview

The architecture exists to satisfy a small set of crosscutting requirements that earlier test-framework iterations only partially met:

1. **Portability across test runners.** The same business logic must drive pytest-bdd today, Robot Framework tomorrow, and any future runner without rewriting steps or operations.
2. **Portability across testbed topologies.** A test written against `CpeDevice` runs on any vendor's CPE as long as the driver satisfies the `CpeDevice` shape — no test-side changes when swapping vendors or transports.
3. **Per-testbed plugins, not a monolith.** Each example owns its own lean plugin with one driver class per device archetype. No multi-inheritance template stack.
4. **Markdown-as-spec.** System-level use cases, BDD scenarios, and reports all live as Markdown / Gherkin in Git — the same collaborative workflow as code.
5. **AI-friendly contracts.** A single typed vocabulary (`testprotocols`) gives LLMs a deterministic reference when translating Gherkin steps into executable code.

### Quality Goals

| Priority | Quality attribute | Scenario |
| --- | --- | --- |
| 1 | **Portability** | A second-vendor CPE driver satisfying `CpeDevice` runs every existing CPE test with zero step changes. |
| 2 | **Composability** | A device that is both a CPE and a SIP phone exposes both capabilities via namespaced attributes; existing single-capability tests work unchanged. |
| 3 | **Maintainability** | A bugfix in a `testoperations` function reaches every example on its next dependency pin — no per-example duplicated logic. |
| 4 | **Type safety** | Static checking (mypy / pyright) catches a missing or misnamed capability method at build time — there is no ABC fallback, so type safety is load-bearing, not advisory. |
| 5 | **Autonomy per example** | Each example boots from its own `docker-compose.yml` + plugin venv. One example breaking does not block work on another. |

### Stakeholders

| Role | Concern |
| --- | --- |
| Test developer | Write a BDD scenario; have it run; understand failures from logs. |
| Plugin author | Implement a driver that satisfies a device protocol; register it via the vitro plugin API. |
| Framework contributor | Evolve `testprotocols` and `testoperations` without breaking downstream examples. |
| AI agent | Translate a Markdown use case into a `.feature` file and matching step definitions, using `testprotocols` as the typed vocabulary. |

## 2. Constraints

- **Python ≥ 3.10**, stdlib-only for `testprotocols` and `testoperations` (no framework imports — this is an invariant, not a guideline).
- **`typing.Protocol` for capability contracts.** No `abc.ABC`. No shared `Template` base. Drivers structurally satisfy protocols; type checking is mandatory in CI.
- **One plugin per testbed**, distributed as a regular Python package (entry-point group `vitro`). Plugins must not import each other.
- **`pytest-vitro` is released and installable from PyPI** (`pip install pytest-vitro`); it is the pytest bridge an example pins for the pytest-bdd runner.
- **Connectivity glue is plugin-owned and composed, not inherited.** Drivers inherit only `VitroDevice` (vitro's lifecycle base). Per-testbed connection helpers (e.g. `cpe_plugin/devices/_connect.py`) are plain module-level functions that drivers call from their `vitro_device_boot` hookimpl. There is no shared "substrate base" class — the wiring is composition, not a class hierarchy.
- **No skin operations.** A function in `testoperations` must add framing (coordination, retry, format conversion); a one-line wrapper over a capability method belongs in a step definition, not the operation pool.

## 3. Context and Scope

### Business Context

vitro-bdd sits between human-authored requirements (Markdown use cases) and the lab that executes them. The same artefact set serves all stakeholders:

- **Domain experts and product owners** write and review system-level use cases in Markdown.
- **Test developers** translate use cases into `.feature` / `.robot` scenarios and the step definitions that automate them.
- **AI agents** (with humans-in-the-loop) accelerate both the spec-side (CMD → TAB) and the synthesis-side (CAPS) work, using `testprotocols` as the typed contract.
- **CI / lab runners** execute the scenarios against real or simulated devices, producing Markdown reports.

![Development and release process](../../Excalidraw/development_and_release_process.svg)

*[Edit source](../../Excalidraw/development_and_release_process.excalidraw)*

The process runs in two parallel tracks. The **spec / contracts track** captures system behaviour as Markdown use cases (CMD), uses AI-assisted authoring to derive BDD scenarios and step definitions (TAB), and standardizes the test interface in `testprotocols` (CTRL). The **synthesize / execute track** builds the product under test against the same contracts (CAPS) and runs the BDD scenarios in the lab through a test-framework bridge into vitro and the per-testbed device drivers (ALT). The detailed building blocks underlying ALT are shown in §5.

### Technical Context

| Boundary | Interface | Protocol |
| --- | --- | --- |
| Test runner ↔ vitro | `pytest-vitro` fixtures / `robotframework-vitro` listener + libraries | Python (in-process) |
| vitro ↔ plugin | pluggy entry-point group `vitro`; hooks `vitro_add_hookspecs`, `vitro_add_devices` | Python (in-process) |
| Plugin driver ↔ device | SSH, serial, telnet, pexpect, HTTP(S), SNMP, … | Substrate-specific, lives inside the plugin |
| Step defs ↔ capability | `device.<capability>.<method>(...)` | `typing.Protocol`-typed |
| Markdown spec ↔ Gherkin | Manual translation (human or AI-assisted) | n/a — both are text artefacts in Git |

## 4. Solution Strategy

The architecture rests on five interlocking choices:

1. **Structural typing for capability contracts.** Capabilities are `@runtime_checkable typing.Protocol` classes in `testprotocols`. Drivers are plain Python classes that assign capability implementations to namespaced attributes (`self.firewall = _FirewallImpl(self)`). Conformance is verified statically by mypy / pyright and at registration time by `isinstance(driver, DeviceProtocol)`.
2. **Aggregate device-shape protocols.** A device protocol (e.g. `CpeDevice`) names the capability attributes a device archetype must expose. Plugins register drivers against these shapes; the `DeviceManager` narrows the type of `get_device(name)` to the matching protocol.
3. **Framework-neutral operations.** `testoperations` functions take capability-typed arguments, raise on operational failure, return facts, and never assert pass/fail criteria — those belong in steps. This is what makes the same operation drive pytest-bdd today and Robot Framework tomorrow.
4. **Per-testbed plugin with composed connectivity.** Each driver inherits `VitroDevice` directly and composes its connectivity from vitro's connection factory (`vitro.libraries.connection_factory`) and plugin-local helper functions. There is no shared "substrate base" — connection setup is just function calls in the driver's `vitro_device_boot` hookimpl. This keeps the wiring substrate-specific without forcing a single class hierarchy onto every testbed.
5. **Markdown-as-spec, Gherkin-as-test.** L0 use cases are Markdown files in each example's `system_use_cases/`. L1 features and Robot tests cover those use cases. The collaborative workflow is plain Git: pull requests review specs and tests together.

## 5. Building Block View

### Level 1 — System

![Software architecture](../../Excalidraw/software_architecture.svg)

*[Edit source](../../Excalidraw/software_architecture.excalidraw)*

The architecture has **five abstraction layers (L0–L4)** that form the design / contract stack, plus a runtime side called **Testbed Implementation** that hosts the test runner and the per-testbed device drivers.

| Layer | Location | Purpose | Depends On |
|-------|----------|---------|------------|
| **L0 — System Use Cases** | `examples/<name>/test_suites/system_use_cases/*.md` | Goal, actors, preconditions, main scenario, extensions — the requirements source. | — |
| **L1 — Test Definition** | `examples/<name>/test_suites/pytest_fw/features/*.feature`, `test_suites/robot_fw/tests/*.robot` | Gherkin scenarios / Robot test cases covering the L0 use cases. | L0 |
| **L2 — Integration Layer** | `examples/<name>/test_suites/pytest_fw/step_defs/*.py`, `test_suites/robot_fw/libraries/*.py` | Thin wrappers (step-defs, keywords) translating L1 to L3 operations or L4 capability calls. | L3, L4 |
| **L3 — Operations** | `testprotocols` repo, `packages/testoperations/src/testoperations/*.py` | Framework-agnostic, assertion-free composition functions over capability protocols. | L4 |
| **L4 — Device Protocols** | `testprotocols` repo, `packages/testprotocols/src/testprotocols/**/*.py` | `typing.Protocol` contracts for capabilities and device shapes — the standardized vocabulary the test stack depends on. | — |
| **Testbed Implementation** | `vitro`, `examples/<name>/vitro_plugins/<short>/`, plus the test framework (`pytest`/`robot`) and its bridge (`pytest-vitro`/`robotframework-vitro`) | Runs the tests: hosts the test framework, orchestrates the testbed (device registration / lifecycle / config), and provides per-testbed device drivers (`VitroDevice` subclasses) that structurally satisfy the L4 protocols. Connectivity glue lives as plugin-local helper functions, not a base class. | L4 (drivers satisfy protocols structurally) |

L3 and L4 live in the **`testprotocols` monorepo** as the framework-neutral pool; L0–L2 live in each example; the Testbed Implementation spans `vitro`, the test-framework bridge, and the per-example plugin (drivers + connectivity glue).

### Level 2 — `testprotocols` Monorepo (CTRL Artifact)

The `testprotocols` repo holds two sibling Python packages, both stdlib-only:

| Package | Responsibility | Examples |
| --- | --- | --- |
| `testprotocols` | Capability protocols (atomic) and device-shape protocols (aggregate), with dataclass models | `Firewall`, `Routing`, `SipPhone`, `Tr069Server`; `CpeDevice`, `AcsDevice`, `SdwanRouterDevice` |
| `testoperations` | Framework-agnostic composition functions over capability protocols | `measure_failover_convergence`, `wait_for_reboot_completion`, `start_http_server` (context-managed) |

Capabilities follow a granularity rule of "bundle by coherent domain; split on evidence" (tracked in `testprotocols/SPLITS.md`). They optionally ship a `<Capability>WhiteBox` extension for deep introspection (e.g. `FirewallWhiteBox.get_kernel_iptables_dump()`), tracked in `testprotocols/LEVELS.md`. Device archetypes in `testprotocols` declare the **black-box mandatory** tier; richer levels surface via plugin-local extended archetypes or route protocols.

```python
# packages/testprotocols/src/testprotocols/sip_phone.py
from __future__ import annotations
from typing import Protocol, runtime_checkable

@runtime_checkable
class SipPhone(Protocol):
    def dial(self, sequence: str) -> None: ...
    def answer(self) -> bool: ...
    def is_connected(self) -> bool: ...
    def hangup(self) -> None: ...
```

### Level 2 — Per-testbed Plugin

A plugin is a regular Python package registered via the `vitro` entry-point group. It owns three things:

```text
examples/<name>/vitro_plugins/<short>/
├── pyproject.toml                 # declares entry-point group "vitro"
└── <short>_plugin/
    ├── __init__.py                # vitro hookimpls: vitro_add_devices, device_type registrations
    └── devices/
        ├── <archetype>.py         # concrete drivers (e.g. rpi_prplos_cpe.py) — inherit VitroDevice
        ├── _connect.py            # connectivity helpers: open_console, close_console (functions, not a base class)
        └── impls/                 # capability implementations (e.g. uci/, cpe_tr069/) assigned to namespaces in __init__
```

A driver inherits `VitroDevice` directly, calls plugin-local connectivity helpers from its `vitro_device_boot` hookimpl, and assigns capability implementations to namespaced attributes:

```python
from typing import ClassVar
from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice

from ._connect import open_console, close_console
from .impls.uci import UciFirewall

class RpiPrplosCpeCliRoute:
    pass

class RpiPrplosCpe(VitroDevice):
    routes: ClassVar[tuple[str, ...]] = ("cli",)
    default_route: ClassVar[str] = "cli"

    def __init__(self, config, cmdline_args):
        super().__init__(config, cmdline_args)
        self._console = None
        
        self.cli = RpiPrplosCpeCliRoute()
        self.cli.firewall = UciFirewall(self)    # satisfies Firewall
        # ... other capability impls assigned to self.cli ...

        # Default-route aliasing — explicit, one line per capability, assigned
        # against the typed route holder (self.cli), NOT
        # getattr(self, self.default_route). The typed path keeps each root
        # capability statically checkable (see §8, "Explicit default-route aliasing").
        self.firewall = self.cli.firewall
        # ... self.routing = self.cli.routing, etc. ...

    @hookimpl
    def vitro_device_boot(self):
        self._console = open_console(self.config, self.cmdline_args, name=self.name)
        # ... post-boot work (e.g. wait for ACS registration) ...
```

Static type checking confirms the **full** structural shape (every method name, signature, return type); the runtime gate (`isinstance(driver, CpeDevice)` at registration) confirms only **attribute presence**. mypy / pyright is therefore a load-bearing safety guarantee, not a code-quality nicety.

### Level 2 — Test-framework Bridge

Two bridges expose vitro-managed devices to a runner:

| Bridge | Mechanism | Scope |
| --- | --- | --- |
| `pytest-vitro` | pytest fixtures + plugin; injects Protocol-typed device handles into step defs | Released on PyPI (`pip install pytest-vitro`) |
| `robotframework-vitro` | `VitroListener` + keyword libraries; `register_teardown` LIFO stack drained at `end_test` | Released as its own repo |

Both bridges wire vitro's lifecycle (boot → register → teardown) into the runner's start/end hooks. Step authors see Protocol-typed handles and never reference concrete plugin classes.

## 6. Runtime View

A scenario run goes through the following sequence:

1. **Boot.** The runner (pytest or robot) starts. The vitro bridge invokes `vitro_add_hookspecs` and discovers plugins via the `vitro` entry-point group.
2. **Inventory.** `DeviceManager` reads `inventory.json` (and any `cmdline_args`), instantiates each driver class for the testbed, and registers it. The registration gate calls `isinstance(driver, DeviceProtocol)` — fails loudly if a capability attribute is missing.
3. **Scenario.** A `.feature` step like `Given the CPE firewall has rule "block-icmp"` triggers a step definition. The step receives a `CpeDevice`-typed handle from a fixture and calls `cpe.firewall.add_rule(...)` — either directly or via a `testoperations` function when framing is needed.
4. **Operations layer.** `testoperations` functions coordinate across devices, apply retry / timeout loops, and convert formats. They raise on operational failure (timeout, missing device). They never assert pass/fail.
5. **Assertions.** Pass/fail logic lives in the step / keyword. The step compares facts returned by operations against thresholds from the scenario data.
6. **Teardown.** Robot listener drains a LIFO stack registered via `register_teardown`; pytest fixtures unwind in finalizer order. Devices release connections.
7. **Report.** The runner emits its native report (pytest-bdd HTML, robot output.xml) plus structured logs aggregated by the example's docker-compose stack.

### Capability-call resolution

```text
phone1.sip_phone.dial("100")
   │       │          │
   │       │          └── method on SipPhone Protocol
   │       └── namespaced attribute — capability scope
   └── device handle, typed as the device protocol (e.g. SipPhoneDevice)
```

Whether `phone1` is a pure SIP phone driver or a multi-capability CPE-with-SIP, the call site is identical because the type checker enforces capability-only access through the protocol.

## 7. Deployment View

Each example is an autonomous testbed:

```text
examples/<name>/
├── docker-compose.yml            # simulation stack (where applicable)
├── vitro_config/                 # config files for vitro (inventory, environments)
├── vitro_plugins/                # per-testbed plugin packages
└── test_suites/
    ├── system_use_cases/         # L0 Markdown
    ├── pytest_fw/                # L1 + L2 (features + step defs)
    └── robot_fw/                 # L1 + L2 (tests + keyword libraries)
```

The recommended local layout uses a dedicated virtual environment per example, installing `vitro`, the chosen runner bridge (`pytest-vitro` or `robotframework-vitro`), `testprotocols`, `testoperations`, and the example's own plugin in editable mode. CI runs each example as an independent job so a regression in one example never blocks the others.

The diagram in `Excalidraw/software_architecture.excalidraw` is the canonical deployment-relevant artefact; substrate-specific topology (cables, VLANs, serial breakouts) is example-local and lives in each example's own docs.

## 8. Crosscutting Concepts

### Structural satisfaction at namespaces

A driver inherits **only `VitroDevice`** (vitro's lifecycle base) and assigns capability implementations as **plain attributes** on `__init__`. Connectivity is composed in via plugin-local helper functions, not via a separate base class. There is no ABC inheritance in the capability layer.

```python
from vitro.devices.base_devices.vitro_device import VitroDevice

class CpeWithSipPhone(VitroDevice):
    def __init__(self, config, cmdline_args):
        super().__init__(config, cmdline_args)
        self.firewall  = _FirewallImpl(self)    # satisfies Firewall
        self.sip_phone = _SipPhoneImpl(self)    # satisfies SipPhone
        self.routing   = _RoutingImpl(self)     # satisfies Routing
```

This makes test code immune to driver-class identity. Whether `phone1` is a `PjsuaPhone` (SIP only) or a `CpeWithSipPhone` (CPE + SIP), `phone.sip_phone.dial(...)` always resolves through the same Protocol.

### Route convention (driver-side transport selection)

When a device exposes capabilities through transports (UCI + TR-069 on a CPE, REST NBI + GUI on an ACS, or even just a single CLI on a WanServer), drivers use a **route convention**:

- Each transport-distinct route is a sub-namespace on the device: `device.uci`, `device.tr069`, `device.cli`.
- A `routes: ClassVar[tuple[str, ...]]` declares discoverable transports.
- A `default_route: ClassVar[str]` selects which route the device-root attributes alias to (`device.firewall` becomes `device.<default_route>.firewall`).
- Route protocols (e.g. `UciRoute`, `Tr069Route`) live **inside the plugin**, never in `testprotocols`. The CTRL artifact stays transport-blind.

**Important:** Even if a device only exposes a single transport (e.g., just a CLI), it must still implement the Route Convention (declaring `routes = ("cli",)` and aliasing the default route). This uniform overhead guarantees:
1. **Generic Parity Testing:** Test functions can blindly iterate `for route in device.routes:` across all devices without type-checking or branching logic.
2. **Type-Safe Introspection:** It allows tests to pin the explicit route (e.g., `device.cli.firewall`) to demand a richer `<Capability>WhiteBox` contract, rather than settling for the black-box contract at the default root.
3. **Future-Proofing:** Adding a second transport later requires zero refactoring of existing step definitions or default capability assignments.

```python
device.firewall.add_rule(chain, rule)              # default route — terse
device.tr069.firewall.add_rule(chain, rule)        # pinned route — explicit
for r in device.routes: getattr(device, r).firewall  # parity over all routes
```

### Explicit default-route aliasing (do not use `getattr`)

The default-route alias in a driver's `__init__` must be assigned **explicitly,
one capability at a time, against the typed route holder** — never via a dynamic
lookup off the `default_route` string:

```python
self.firewall = self.cli.firewall        # ✅ typed: self.cli.firewall is Firewall
self.routing  = self.cli.routing         # ✅ each root attribute keeps its type
```

```python
default = getattr(self, self.default_route)   # ❌ returns Any — the route's type is lost
self.firewall = default.firewall              # ❌ default.firewall is Any → root attr untyped
```

`getattr(self, self.default_route)` resolves an attribute named by a **runtime
string**, so the type checker cannot know which route holder comes back — the
result is `Any`, and every capability aliased off it (`default.firewall`,
`default.routing`) is `Any` too. The device-root capabilities are exactly the
ones step definitions reach through the terse default-route access
(`device.firewall…`), so the dynamic form silently switches off mypy / pyright on
the framework's most-used access path: a misspelled capability, a wrong
signature, or a capability missing at the root all slip through. The registration
`isinstance` gate checks attribute **presence** only, not type — it is not a
backstop for this.

Assigning against the concretely-typed route holder (`self.cli`) instead keeps
the whole chain checked: `self.cli.firewall` carries the declared `Firewall`
type, the assignment is verified, the root attribute stays precisely typed, and
IDEs keep autocomplete and go-to-definition. The cost is a few explicit lines and
naming the default route in code rather than reading it from the string — a
deliberate trade, because **type safety here is load-bearing, not advisory**
(Quality Goal 4). Keep the `routes` / `default_route` class vars for declarative
discovery, and keep the explicitly-aliased route in step with `default_route`;
just do the *aliasing* itself explicitly. (Note this is distinct from the parity
loop above: `for r in device.routes: getattr(device, r)…` is deliberately generic
test-side introspection over *all* routes, where `Any` is the right and expected
type — the rule here is only about the driver's per-capability root alias.)

### Operations discipline

| Rule | Why |
| --- | --- |
| Framework-agnostic (no `pytest`, `pytest_bdd`, `robot` imports) | The same function must drive any runner. |
| Assertion-free (return facts, raise on operational failure) | Pass/fail is the step's job; mixing the two binds an operation to one scenario. |
| No skin ops (no one-line wrappers over capability methods) | An operation must add framing — coordination, retry, conversion — or it just adds an indirection. |

### Step delegation rule

Step definitions may:

1. Call a `testoperations` function when there is framing.
2. Call a capability method directly when there is no framing.
3. Never reference a concrete plugin driver class — always go through the capability protocol.
4. Pin a route only when the test needs it; default-route access is preferred for portability.
5. **Never access the raw console directly** (no `device.console.sendline` or `pexpect` inside step definitions). If a test needs diagnostic introspection (e.g., checking active UDP sockets), that logic must be encapsulated within the driver and formally exposed via a `<Capability>WhiteBox` protocol (e.g., `SipPhoneWhiteBox`).

### Unit testing and mocking protocols

Because capability protocols rely on type hints for nested namespaces (e.g., `netem: NetemController`), standard Python `MagicMock(spec=...)` cannot be used to mock aggregate devices, as it rejects assignments to annotated attributes. Test suites in `vitro-bdd` deliberately use plain `MagicMock()` for device handles to allow compositional setup (e.g., `device.netem = MagicMock()`). This removes runtime contract validation during test execution; therefore, **running static type checkers (mypy/pyright) against the test code itself is mandatory** to ensure tests are calling valid protocol methods and haven't fallen into the "black hole" of a plain mock.

### Configuration

- `vitro_config/inventory.json` — per-testbed device list (mapped to drivers by `device_type`).
- `vitro_config/environments/*.json` — environment-specific overrides (lab, simulator, CI).
- `examples/<name>/test_suites/system_use_cases/*.md` — L0 requirements; the source of truth for what the BDD scenarios cover.

#### Configuration boundary — three tiers

The config files are **vitro's input, and only vitro's**. vitro's own initialization makes the boundary concrete: `vitro.main` reads the files exactly once, `parse_vitro_config` merges each inventory device entry with its `environment_def` block into one **per-device config slice**, and `vitro_register_devices` constructs each driver as `device_class(device_config, cmdline_args)` — the slice is *injected*; no driver receives a file path to open.

| Tier | Reads |
| --- | --- |
| Orchestrator (vitro) | the config **files**, once, at startup |
| Driver / capability impl | the injected `self._config` slice (plus, in deployment hooks, the in-memory `VitroConfig`); publishes the facts as typed properties |
| Steps, keywords, helpers, operations | the typed properties off the device object — never a file, never the raw slice |

Rules that follow, per layer:

- A **driver** never calls vitro's `get_json()`, never `open()`s a config path, and never re-parses `cmdline_args.env_config` / `cmdline_args.inventory_config`. Every `VitroDevice` stores `cmdline_args`, so that leak is *possible* — it is prohibited: a driver property implemented as a file read bypasses the orchestrator's merge and can no longer be unit-tested by constructing the driver with a plain dict. The driver's initialization job is precisely to turn the injected slice into typed properties.
- A **capability impl** reads the device's typed properties, or a slice its driver explicitly hands down. It touches neither files nor `VitroConfig`.
- **Deployment hooks** may read the hook-passed `VitroConfig` (in-memory, orchestrator-provided, deployment-time only). When the fact needed is a peer *device's* property, prefer a typed `device_manager` lookup over the raw config dict.
- The **test layer** reads device facts off the component object only. The pytest-vitro `vitro_config` fixture exposes the whole parsed config; it exists for orchestrator-level plumbing and is off-limits in step defs, keywords, helpers, and conftest modules.
- **Secrets are a separate channel** (process environment / keyring — e.g. a boot hook resolving an API key through the plugin's secrets helper). Credentials are deliberately excluded from the config files; resolving one there is not a config-file read, and must not be "fixed" by moving the credential into the inventory.

Two independent readers of one file drift: the orchestrator applies merges and defaults on the way from file to object, so any layer that re-reads the raw file can assert against a value the system under test was never given — and the disagreement is silent. The create-test-suite methodology judges the test-layer rule at its G3 gate as `G3-SEM-07` and the driver-layer rule as `G3-SEM-08`.

## 9. Architecture Decisions

The decisions that shape this architecture are recorded in `docs/adr/`. Each ADR is immutable once accepted; superseded decisions get a new ADR that links back.

| ID | Decision | Status |
| --- | --- | --- |
| [ADR-0001](../adr/0001-use-typing-protocol-for-capability-contracts.md) | Use `typing.Protocol` for capability contracts | Accepted |
| [ADR-0002](../adr/0002-vitrodevice-only-connectivity-as-needed.md) | Drivers inherit only `VitroDevice`; use vitro's connectivity solutions as needed | Accepted |
| [ADR-0003](../adr/0003-separate-test-framework-bridges.md) | Distribute `pytest-vitro` and `robotframework-vitro` as separate packages | Accepted |
| [ADR-0004](../adr/0004-markdown-system-use-cases.md) | Markdown system use cases as the requirements source of truth | Accepted |

## 10. Quality Requirements

| Attribute | Scenario | Measure |
| --- | --- | --- |
| Portability | A new vendor CPE driver runs all `examples/cpe-gateway` scenarios without step changes. | Number of test-suite changes required = 0. |
| Type safety | A driver missing a method declared on its device protocol fails CI. | mypy / pyright job is a CI gate; failure on the protocol diff. |
| Performance (test boot) | An example's full plugin + device-manager boot completes in under 30 s on a developer laptop. | Wall clock on `pytest --co` for a smoke scenario. |
| Maintainability | A fix to a `testoperations` function reaches every example through dependency pinning, with no per-example code change. | `git diff` on examples after the fix lands. |

## 11. Risks and Technical Debt

| Risk / Debt | Impact | Mitigation |
| --- | --- | --- |
| No shared connectivity package means similar `_connect.py` helpers across plugins. | Drift between examples (e.g. small differences in prompt regex handling, login flow). | Periodic refactor cycles; promote a helper to vitro's `connection_factory` only on evidence of cross-plugin reuse. |
| Static-type-check is load-bearing but easy to skip. | Silent shape violations surface as `AttributeError` at first call. | mypy / pyright is mandatory in CI; the registration `isinstance` is a shallow safety net, not a contract verifier. |
| Capability granularity will evolve. | Splits / merges may force consumers to update Protocol-typed signatures. | Track signals in `testprotocols/SPLITS.md` and `testprotocols/LEVELS.md`; act on ≥2 entries pointing at the same seam. |
| Architecture decisions are still few. | Future changes may need rationale not yet captured. | Write a new ADR for any decision that survives a second design discussion or touches more than one component. |

## 12. Glossary

| Term | Definition |
| --- | --- |
| ALT | Automated Lab for Testing — the fifth process phase. Runs the BDD scenarios against real or simulated devices through the test-framework bridge, vitro, and the per-testbed plugin's drivers. |
| BDD | Behaviour-Driven Development. Tests written as Gherkin scenarios (Given / When / Then). |
| Capability protocol | `typing.Protocol` describing one coherent domain (e.g. `Firewall`, `SipPhone`). |
| CAPS | Curated Agentic Product Synthesis — the fourth process phase. AI-assisted (human-in-the-loop) development of product features against the `testprotocols` contracts. |
| CMD | Collaborative Markdown Definition — the first process phase. System behaviour captured as system-level use cases in Markdown under each example's `system_use_cases/`. |
| CTRL artifact | Common Test Resource Layer — the third process phase and its artifact: the `testprotocols` monorepo. Framework-neutral pool of contracts + operations. |
| Device protocol | `typing.Protocol` aggregating the capability attributes a device archetype exposes (e.g. `CpeDevice`). |
| Hookimpl | A pluggy hook implementation contributed by a plugin (e.g. `vitro_add_devices`). |
| L0 … L4 | Five abstraction layers — use cases, features, step defs, operations, protocols. |
| Route convention | Driver-side pattern for multi-transport devices: sub-namespaces (`device.uci`, `device.tr069`), default-route aliasing, `routes` tuple. |
| Skin op | A one-line operation that just forwards arguments to a capability method. **Forbidden** — call the capability directly from the step. |
| Structural satisfaction | A driver satisfies a Protocol by having the right attributes / methods, not by inheriting from it. |
| Connectivity glue | Plugin-local helper functions (e.g. `_connect.py: open_console`) that wrap `vitro.libraries.connection_factory` for the testbed's specific connection types (serial console, authenticated SSH, local cmd). Composed into drivers via function calls, not inherited. |
| TAB | Test Automation Bridge — the second process phase. AI-assisted (human-in-the-loop) generation of BDD scenarios, step / keyword definitions, and unit tests from the L0 use cases. |
| `testoperations` | Framework-agnostic composition functions over capability protocols. Stdlib-only; no framework imports. |
| `testprotocols` | The CTRL monorepo containing both capability + device protocols and the composition layer. |
| `vitro` | The framework: pluggy plugin manager, `VitroDevice` lifecycle base, `DeviceManager`, configuration loading. |
| `vitro-bdd` | This repo — the example cookbook. Each example demonstrates a full testbed built on vitro + testprotocols + a per-testbed plugin. |
| `pytest-vitro` / `robotframework-vitro` | Test-framework bridges that expose vitro-managed devices to pytest and Robot Framework respectively. |
