# ADR-0001: Use `typing.Protocol` for capability contracts

| Field | Value |
| --- | --- |
| Status | Accepted |
| Date | 2026-05-21 |
| Deciders | rjvisser |
| Related | [architecture-overview.md](../architecture/architecture-overview.md) §5, §8 |

## Context

boardfarm-bdd used `abc.ABC` Template base classes to express the contract between test code and device drivers. Drivers had to inherit from a Template (or several, in the multi-capability case), which produced three recurring frictions:

1. **Multi-inheritance brittleness.** A device that played more than one role (e.g. a CPE that is also a SIP phone) had to inherit from multiple Template classes. Method names collided; MRO surprises were common; refactoring a Template touched every driver in the tree.
2. **Coupling test code to driver class identity.** Step definitions imported concrete driver classes or Template bases; swapping a vendor implementation required matching the inheritance chain, not just the method shape.
3. **Friction in unit tests.** Mocking a Template required either subclassing it (and re-implementing every abstract method) or constructing a manual mock. There was no zero-cost stand-in for a contract.

The architecture goal — portability across testbed topologies and vendors — needs a contract mechanism that the test code can depend on *without* dragging driver-class identity along.

## Decision

Use `typing.Protocol` (with `@runtime_checkable`) for every capability and device-shape contract in `testprotocols`. Drivers are plain classes that **structurally** satisfy the protocols by exposing the right namespaced attributes and methods; they never inherit from a capability contract.

Conformance is verified by two complementary mechanisms:

- **Static (mandatory).** mypy / pyright checks the full structural shape — method names, signatures, return types — at build time. This is a CI gate, not a code-quality nicety.
- **Runtime (boot-time, shallow).** `isinstance(driver, DeviceProtocol)` at registration confirms attribute *presence*. It does not verify method shape.

## Consequences

### Positive

- Drivers compose capabilities as namespaced attributes (`self.firewall = …`, `self.sip_phone = …`) without inheritance gymnastics.
- A second-vendor driver that exposes the same attribute shape is automatically interchangeable — the type checker doesn't care about the class name.
- `Mock` / `MagicMock` satisfies any protocol for free. Step definitions, operations, and capability implementations can all be unit-tested without writing fixture classes.
- The `testprotocols` package stays stdlib-only and framework-neutral; no inheritance forces it to import anything from `vitro`, `pytest`, or `robot`.

### Negative

- **Static type checking is load-bearing.** Without mypy / pyright as a CI gate, a missing or misnamed method on a capability implementation surfaces only at first call as `AttributeError`, with no breadcrumb back to the misshapen impl. The runtime `isinstance` gate is a shallow safety net.
- Protocol satisfaction is implicit. A reader of a driver cannot tell from the class declaration which protocols it satisfies — they have to read the `__init__` and consult the type checker.

### Neutral

- Granularity choices (one big Protocol vs. several narrow ones) become tracked engineering decisions in `testprotocols/SPLITS.md` and `testprotocols/LEVELS.md`, since structural typing makes both directions cheap.

## Options Considered

| Option                                                   | Pros                                                                                   | Cons                                                                                  |
| -------------------------------------------------------- | -------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Keep `abc.ABC` Template hierarchy                        | Familiar; inheritance is explicit                                                      | Multi-inheritance brittleness; couples tests to class identity; mocks are heavyweight |
| **`typing.Protocol` with `@runtime_checkable` (chosen)** | Structural typing; multi-capability is just composition; mocks free; framework-neutral | Static type check becomes mandatory; runtime gate is shallow                          |
