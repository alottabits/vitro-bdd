# ADR-0002: Drivers inherit only `VitroDevice`; use vitro's connectivity solutions as needed

| Field | Value |
| --- | --- |
| Status | Accepted |
| Date | 2026-05-21 |
| Deciders | rjvisser |
| Related | [architecture-overview.md](../architecture/architecture-overview.md) §4, §5, §8; [ADR-0001](0001-use-typing-protocol-for-capability-contracts.md) |

## Context

boardfarm shipped a heavyweight inherited base — `LinuxDevice` — that every Linux-style driver had to extend. Inheriting `LinuxDevice` gave a driver an `execute_command`, an SSH/serial console, iptables parsers, interface helpers, and a long tail of utility methods. Drivers for non-Linux substrates (vendor RTOS consoles, BSD, hardware-only break-outs) had to fork or work around the assumptions baked into the base.

Two observations made this base-class approach worth dismantling:

1. **Connectivity overhead is testbed-specific.** Linux/SSH is one shape; vendor RTOS serial is another; an ACS-only managed device may have no shell at all. A single inherited base forces a single opinion onto every testbed.
2. **Connectivity is internal plumbing — invisible to tests.** Automated tests depend only on `testprotocols` (capability + device protocols) and `testoperations` (composition functions). They never see how a capability implementation actually talks to a device. The portability objective — write a test against `CpeDevice`, run it on any conforming driver — is unaffected by which connectivity primitives a driver uses internally.

`vitro` already provides the connectivity building blocks (`vitro.libraries.connection_factory`, `VitroPexpect`, `SSHConnection`, `SerialConnection`, …) as importable functions and classes. Drivers can call them directly when they need them, without inheriting a base that bundles them all.

## Decision

Drivers inherit **only `VitroDevice`** — vitro's lifecycle base, which provides plugin registration, config wiring, and the `@hookimpl`-decorated lifecycle slots (`vitro_device_boot`, etc.).

Connectivity is composed in, not inherited:

- Per-testbed plugins expose connectivity helpers as plain module-level functions (typical convention: `<plugin>/devices/_connect.py` with functions like `open_console`, `close_console`).
- Those helpers wrap `vitro.libraries.connection_factory` with the testbed's specific connection types (serial/picocom for console-driven CPE, authenticated SSH for Linux containers, etc.).
- Drivers call the helpers from their `vitro_device_boot` (or equivalent) hookimpl. Composition by function call, not by class hierarchy.

There is no shared "substrate base" class — neither in `vitro` nor in a sibling package. Connectivity is used on an *as-needed* basis per testbed.

## Consequences

### Positive

- **Zero inheritance tax.** A driver inherits exactly one class (`VitroDevice`) for the lifecycle contract. Nothing else is forced on it.
- **Substrate flexibility.** Linux/SSH today, RTOS-serial tomorrow, ACS-only the day after — each testbed wires up only what it actually uses.
- **Portability is unaffected.** Tests go through `testprotocols` capabilities; the connectivity choice is invisible to them. A second testbed satisfying the same device protocol runs the same tests regardless of how it talks to its devices.
- **Smaller surface to learn.** A new plugin author reads `VitroDevice`'s lifecycle hooks and `connection_factory`'s arguments — that is the full vocabulary.

### Negative

- **Some duplication across plugins.** Each plugin's `_connect.py` is structurally similar (config-to-kwargs marshalling, prompt regex defaults, login flow). When two plugins converge on the same helper, the right move is to promote it into `vitro.libraries.connection_factory`, not to introduce a shared bases package.
- **No single "look here for substrate plumbing" location.** Onboarding to a new example means reading that example's plugin module, not a shared base in a sibling repo.

### Neutral

- The plumbing is invisible to tests by design. That makes test review fast (the test only references protocols) but also means a connectivity bug only surfaces when the lifecycle hook actually runs in the lab.

## Options Considered

| Option | Pros | Cons |
| --- | --- | --- |
| Keep a `LinuxDevice`-style heavyweight inherited base in vitro | Familiar shape from boardfarm; one place to find utilities | Substrate-coupled; forces a single opinion onto every testbed; bloats vitro |
| Separate substrate-bases package (e.g. `vitro-linux-bases`) | Decouples substrate code from vitro releases | Still couples driver class hierarchy to a substrate choice; needs a sibling repo per substrate; coordination overhead |
| **`VitroDevice` only + per-plugin connectivity helpers (chosen)** | Zero inheritance tax beyond lifecycle; substrate-appropriate per testbed; portability unaffected because tests don't see connectivity | Some duplication of helpers across plugins until usage patterns justify promotion into vitro |
