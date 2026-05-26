# ADR-0003: Distribute `pytest-vitro` and `robotframework-vitro` as separate packages

| Field | Value |
| --- | --- |
| Status | Accepted |
| Date | 2026-05-21 |
| Deciders | rjvisser |
| Related | [architecture-overview.md](../architecture/architecture-overview.md) §5 (Level 2 — Test-framework Bridge), §11 |

## Context

vitro orchestrates testbeds: it loads inventory, instantiates drivers via the `vitro` entry-point group, wires lifecycle hooks, and exposes a `DeviceManager` for lookup. Vitro itself does not run BDD scenarios — that is the test runner's job (`pytest` with pytest-bdd, or `robotframework`).

Each runner needs a thin **bridge** that:

1. Discovers vitro-managed devices and exposes them to step / keyword authors (pytest fixtures for pytest-bdd; keyword libraries + a `VitroListener` for Robot Framework).
2. Wires vitro's boot / teardown into the runner's own start/end hooks so the lifecycle obeys the runner's flow control.

There were three plausible places to put this bridge code: inside `vitro` itself, inside a single multi-runner bridge package, or as one package per runner.

## Decision

Distribute one bridge **per runner**, each as its own Python package:

- **`pytest-vitro`** — pytest plugin + fixtures. Currently lives on a dedicated branch of the `pytest-palco` repository pending the official release; documentation already refers to the package by its target PyPI name.
- **`robotframework-vitro`** — `VitroListener` + keyword libraries. Released as its own repo.

`vitro` itself contains no runner-specific code. A future runner gets its own bridge package without forking vitro.

## Consequences

### Positive

- **vitro stays runner-neutral.** Adopters using Robot, pytest, or a future runner depend on the same `vitro` release; only the bridge changes.
- **Independent release cadence.** A bug in the pytest bridge gets a `pytest-vitro` point release without forcing a `vitro` rebuild and re-test cycle for Robot users.
- **Mental model is clear.** Each bridge is small, single-purpose, and easy to read end-to-end. Step / keyword authors know exactly where the fixture / listener boundary lives.
- **Future runners are first-class.** Adding a third runner does not require touching the existing two bridges or vitro.

### Negative

- **More repositories to maintain.** Three packages (`vitro`, `pytest-vitro`, `robotframework-vitro`) instead of one bundled distribution. CI and release workflows are triplicated.
- **`pytest-vitro` is currently unreleased.** It lives on a branch of the `pytest-palco` repository while the rename and public release are finalized. Adopters cannot `pip install pytest-vitro` from PyPI today; this ADR documents the target, not the current shelf state.

### Neutral

- The bridge boundary is the natural place to plug in runner-specific tooling (HTML reporters, allure plugins, Robot listeners for traceability). That extension surface is bridge-local, not vitro-local.

## Options Considered

| Option | Pros | Cons |
| --- | --- | --- |
| Bundle pytest + robot support inside `vitro` | One install; one repo | Couples vitro to runner ecosystems; future runners require vitro releases; bloats vitro for users of just one runner |
| Single multi-runner bridge package | One bridge repo to maintain | Runner-specific code (pytest fixtures + Robot listener) coexists in one package, even though they share nothing; install pulls in both runners |
| **One bridge per runner (chosen)** | Runner-neutrality; independent releases; clear boundary | More repos to maintain; `pytest-vitro` still on a branch pending the official release |
