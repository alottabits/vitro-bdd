# Python Protocols — the typing principle behind the framework

| Field | Value |
| --- | --- |
| Status | Draft |
| Author(s) | rjvisser |
| Date | 2026-06-07 |
| Stakeholders | test engineers, plugin authors, anyone reading the test code for the first time |

This is a **Python primer**, not an architecture document. It explains the one
language feature the whole framework rests on — `typing.Protocol` — and then walks
a small, self-contained four-layer example, listed in full below, that shows
exactly how we apply it. Once you understand that example you understand the
structure of every test suite in the repo; the rest is the same moves at a larger
scale.

For *why* the framework is built this way (portability, the L0–L4 layering, the
route convention, operations discipline), read
[architecture-overview.md](architecture-overview.md). This document only teaches the
Python.

## 1. The problem protocols solve

Tests must run against many different devices — a real CPE, a SIP phone, a
simulated appliance — without the test code knowing or caring which concrete class
it is talking to. The test only needs to know: *"this thing can do `gpv()`"* or
*"this thing has a firewall I can add a rule to"*.

There are two classic ways to express "this thing can do X" in Python, and we
reject the first one:

| Approach | How conformance is declared | Why we do **not** use it |
| --- | --- | --- |
| **Nominal typing** (`abc.ABC`, base classes) | A class conforms by *inheriting* from the base. `class MyDevice(DeviceBase): ...` | Forces every driver into our class hierarchy. A vendor SDK object can never "be a" `DeviceBase` without us wrapping and subclassing. Couples the test code to inheritance. |
| **Structural typing** (`typing.Protocol`) | A class conforms by *having the right methods/attributes* — no inheritance, no import of the contract. | A driver satisfies the contract just by *shape*. Swap vendors freely; the test never changes. This is what we use. |

Structural typing is "static duck typing": if it walks like a duck and quacks like
a duck, the **type checker** accepts it as a duck — and it checks this *before* the
test ever runs.

## 2. `typing.Protocol` in three steps

### Step 1 — Define the shape (the contract)

A `Protocol` class lists the methods/attributes a conforming object must have. The
bodies are `...` — a protocol describes *what you can call*, never *how it works*.

```python
from typing import Protocol, runtime_checkable

@runtime_checkable
class SipPhone(Protocol):
    def dial(self, sequence: str) -> None: ...
    def answer(self) -> bool: ...
    def is_connected(self) -> bool: ...
    def hangup(self) -> None: ...
```

### Step 2 — Write an implementation that *does not* inherit it

```python
class PjsuaPhone:                       # note: does NOT inherit SipPhone
    def dial(self, sequence: str) -> None:
        ...                             # real pjsua calls here
    def answer(self) -> bool:
        ...
    def is_connected(self) -> bool:
        ...
    def hangup(self) -> None:
        ...
```

`PjsuaPhone` satisfies `SipPhone` purely because it has the four methods with
matching signatures. No import of `SipPhone`, no subclassing.

### Step 3 — Type a function against the protocol, never the class

```python
def make_a_call(phone: SipPhone, number: str) -> bool:
    phone.dial(number)
    return phone.is_connected()
```

`make_a_call` accepts *any* object shaped like a `SipPhone` — `PjsuaPhone` today, a
`SimulatedPhone` tomorrow, with zero changes here.

### Two layers of checking

| When | What checks it | What it catches |
| --- | --- | --- |
| **Build time** (mypy / pyright) | The static type checker reads the annotations. | The **full** shape — every method name, every parameter, every return type. A typo like `phone.dile(...)` fails here. |
| **Run time** | `@runtime_checkable` lets you do `isinstance(phone, SipPhone)`. | Only **attribute presence** — that the methods *exist*. It does **not** verify signatures. |

Because the runtime check is shallow, **static type checking is load-bearing, not
optional**. Running mypy / pyright over the test code is how we guarantee a driver
actually fulfils its contract. That is why the test-authoring workflow treats a
missing type checker as a hard stop, not a warning.

The run-time check has one concrete home in the framework: when the test runner
boots a testbed, its **device manager calls `isinstance(driver, <DeviceProtocol>)`**
during registration to confirm each driver exposes the capabilities the tests
expect (a missing attribute fails loudly, then). That single check is the only
reason a device-shape protocol needs the `@runtime_checkable` decorator — the
4-layer example below never calls `isinstance` directly.

## 3. How the framework applies this — a worked example

The whole framework structure fits in ~50 lines. The example below models a TR-069
ACS device, an operation that reads a parameter from it, a driver that implements
it, and a test that drives the operation. *(An **ACS** — Auto Configuration Server
— is the server that CPEs phone home to under the TR-069 protocol; `gpv` / `spv`
are its "get / set parameter value" calls. The domain is incidental — only the
shape matters.)* It is organized into four layers — the same four that every test
suite in the repo uses, just smaller:

```text
1. CONTRACTS    protocols/tr069.py        # what you can call, and where to find it
2. OPERATIONS   operations/tr_069.py      # reusable logic typed against the contracts
3. DRIVER       my_device.py              # a concrete device that satisfies the contracts
4. TEST         test_device.py            # drives actions through the protocols + operations
```

The four listings below are complete — you can read the entire example without
leaving this page.

### Layer 1 — Contracts (`protocols/tr069.py`)

Two *kinds* of protocol live here, and the distinction matters:

```python
from typing import Protocol, runtime_checkable

# (a) a CAPABILITY protocol — "what you can call": one coherent ability
class _P_Tr069server(Protocol):
    def gpv(self) -> str: ...       # get parameter value → returns the value
    def spv(self) -> None: ...      # set parameter value → returns nothing

# (b) a DEVICE protocol — "where to find it": which capabilities a device exposes
# @runtime_checkable so the device manager can isinstance-check the driver at boot (§2).
@runtime_checkable
class AcsDevice(Protocol):
    tr_069_server: _P_Tr069server
```

- **Capability protocol** (`_P_Tr069server`) — a single coherent ability. The `_P_`
  prefix and leading underscore are just an example-local tag — *"this is a
  capability protocol, kept private to this module."* They are **not** a framework
  convention: real `testprotocols` capability protocols are public and plainly named
  (`Firewall`, `Routing`, `SipPhone`, `Tr069Server`).
- **Device protocol** (`AcsDevice`) — an *aggregate* that says "a device of this
  shape has a `tr_069_server` attribute that is itself a `_P_Tr069server`". It is a
  protocol whose members are *attributes typed by other protocols*. This nesting —
  a capability reached through a **named attribute** on a device — is the single
  most important structural idea in the framework. A real device protocol usually
  lists several such attributes (e.g. a CPE shape declares `firewall`, `routing`,
  and more); this example keeps a single capability to stay focused.

> **Generics are optional — this example skips them.** `gpv()` returns a concrete
> `str`. A capability protocol *can* be generic — `Generic[T]` with
> `def gpv(self) -> T: ...` — when the return type legitimately varies between
> drivers (one returns `str`, another a parsed dataclass). Reach for that only when
> the variation is real; here we stay concrete to keep the focus on structure.

### Layer 2 — Operations (`operations/tr_069.py`)

An operation is reusable logic typed **against the contracts**, never against a
concrete class:

```python
from ..protocols.tr069 import AcsDevice

def get_parameter_value(acs: AcsDevice, params: str) -> str:
    # acs.gpv()                      # WRONG — gpv lives on the capability, not the device root
    return acs.tr_069_server.gpv()   # RIGHT — reach the capability through its named attribute
```

Note the access path `acs.tr_069_server.gpv()`: **device → named capability
attribute → method**. You never call a capability method on the device root; you go
through the attribute that the device protocol declared. This is exactly the
`device.firewall.add_rule(...)` shape you see throughout the real test suites.

> **Why take the whole device here?** Only to *show* that navigation. An operation
> should take the **narrowest contract that does its job** — and most production
> `testoperations` take a single **capability** (e.g. `reset_to_factory_default(firewall:
> Firewall)`, `call_a_phone(caller: SipPhone, …)`), which decouples them further.
> Take the device root (or several devices) only when the operation must reach
> *across* capabilities, or needs to pin a specific route.

### Layer 3 — Driver (`my_device.py`)

The driver is the only place a concrete vendor implementation lives. This device
is an ACS — it exposes the **one** `tr_069_server` capability, reachable over **two
transports** (a GUI and an API). The driver implements that capability for each
transport, groups them under route sub-namespaces, and **assigns the default to the
attribute the device protocol named**:

```python
from .protocols.tr069 import _P_Tr069server

# --- capability implementations (concrete, vendor-specific) ---
# The implementation classes conform to _P_Tr069server purely by SHAPE — they never
# inherit it (exactly as in §2). The route namespaces below declare each slot as the
# protocol type (the one place this file names it), and THAT is what lets the checker
# verify the impl fits: give _Tr069ServerImpl a wrong return type and pyright fails here.
class _Tr069ServerImpl:
    def gpv(self) -> str: return "GPV response from Tr069ServerImpl"
    def spv(self) -> None: ...

class _Tr069ServerImplGUI(_Tr069ServerImpl): ...   # same capability, via the GUI
class _Tr069ServerImplAPI(_Tr069ServerImpl): ...   # same capability, via the API

# --- route sub-namespaces: each declares its capability slots as the protocol ---
class _Gui:
    def __init__(self):
        self.tr_069_server: _P_Tr069server = _Tr069ServerImplGUI()

class _Api:
    def __init__(self):
        self.tr_069_server: _P_Tr069server = _Tr069ServerImplAPI()

# --- the driver: assembles the routes and aliases a default one to the root ---
class MySpecialDevice:                 # NOTE: does NOT inherit AcsDevice
    def __init__(self):
        self.gui = _Gui()              # GUI transport ("route")
        self.api = _Api()              # API transport ("route")

        # default-route alias: the device root points at the API route's capability.
        # Assign EXPLICITLY against the typed route holder (self.api), one capability
        # at a time — NOT getattr(self, self.default_route), which the type checker
        # sees as Any and which would silently un-type this root attribute. Production
        # drivers keep a `default_route` class var for discovery but still alias
        # explicitly (architecture-overview.md §8, "Explicit default-route aliasing").
        self.tr_069_server = self.api.tr_069_server
```

`MySpecialDevice` is accepted as an `AcsDevice` **without inheriting it** — it has a
`tr_069_server` attribute of the right shape, so it structurally satisfies the
contract.

This driver also shows, in miniature, the framework's **route convention**: the
same capability is reachable two ways —

- `device.gui.tr_069_server` — the GUI transport, pinned explicitly;
- `device.api.tr_069_server` — the API transport, pinned explicitly;
- `device.tr_069_server` — the **default route**, an alias to whichever transport
  the driver chose as default (`api` here).

In the production drivers these sub-namespaces are real transports like
`device.cli`, `device.uci`, `device.tr069`. The principle is identical: a device
groups its capabilities under named route attributes and aliases one of them to the
root for terse, portable access. (Full rules in
[architecture-overview.md](architecture-overview.md) §8.)

### Layer 4 — Test (`test_device.py`)

This is where the principle pays off. The test is written against the **protocol**
and the **operation** — it never names, imports, or depends on the concrete driver:

```python
from .protocols.tr069 import AcsDevice
from .operations.tr_069 import get_parameter_value

# Typed against the PROTOCOL — runs against ANY driver that satisfies AcsDevice.
def my_test(acs: AcsDevice):
    assert get_parameter_value(acs=acs, params="Device.DeviceInfo.")

if __name__ == "__main__":
    # A standalone script has no test runner, so it builds a driver to run against.
    # This is the ONLY place the concrete class is named.
    from .my_device import MySpecialDevice
    my_test(acs=MySpecialDevice())     # MySpecialDevice satisfies AcsDevice → accepted
```

`my_test` and `get_parameter_value` are both typed as `AcsDevice`, so neither knows
or cares which concrete class it received — swap in any other ACS driver and the
test runs unchanged. That is the whole payoff: **the test depends on the protocol
and the operation, not on the driver.**

> **Pinning a transport.** Because each route sub-namespace *also* satisfies
> `AcsDevice` (it, too, has a `tr_069_server`), an operation can equally be handed
> `device.gui` to force the GUI transport — the route convention's escape hatch,
> used only when a test needs a specific transport. Route attributes are
> plugin-local and not part of `AcsDevice`, so pinning is the documented exception,
> not the default.

> **In a real vitro suite the test never builds the driver.** A `pytest-vitro`
> fixture hands the step a handle already typed as the device protocol
> (`AcsDevice`); there is no `import MySpecialDevice` and no `__main__` block. Apart
> from that wiring, the body of `my_test` above is exactly what a real step looks
> like.

## 4. The same four moves, at full scale

The example's four layers map one-to-one onto where things live in a real vitro
test suite:

| Example layer | Real-world home | What it becomes |
| --- | --- | --- |
| Contracts (`protocols/tr069.py`) | `testprotocols` monorepo | Capability protocols (`Firewall`, `SipPhone`, …) + device-shape protocols (`CpeDevice`, `SdwanRouterDevice`, …) |
| Operations (`operations/tr_069.py`) | `testoperations` (sibling package) | Framework-agnostic composition functions, assertion-free |
| Driver (`my_device.py`) | the per-testbed plugin under `vitro_plugins/<short>/` | A `VitroDevice` driver + capability impls in `devices/impls/`, attached to route namespaces |
| Test (`test_device.py`) | `test_suites/pytest_fw/` (steps + features) | BDD step definitions that reach devices through the **device-shape protocol**, never the concrete driver |

The conceptual moves are identical at both scales:

1. A **protocol** declares a typed shape (`AcsDevice` → `CpeDevice`,
   `SdwanRouterDevice`).
2. An **operation** takes a capability-typed argument and runs logic over the
   methods the protocol promises — returning facts, never asserting pass/fail.
3. A **driver** attaches capability implementations to route sub-namespaces and
   aliases a default route to the root.
4. A **test** reaches the device through the device-shape protocol, never through
   `isinstance(device, MySpecialDevice)` or by importing the concrete class.

## 5. Rules of thumb when you write this code

- **Type signatures against protocols, never concrete classes.** A step or
  operation that names `PjsuaPhone` instead of `SipPhoneDevice` has broken the
  portability guarantee.
- **Protocol bodies are `...`** — they describe the call surface, never the
  behaviour.
- **Reach capabilities through their named attribute** (`device.firewall.add_rule`),
  not off the device root.
- **Prefer the default route** (`device.firewall`); pin a route (`device.cli.firewall`)
  only when the test genuinely needs that transport.
- **Alias the default route explicitly** in the driver — `self.firewall = self.cli.firewall`,
  one capability per line against the typed route holder. Never
  `getattr(self, self.default_route)`: a string-named lookup is `Any` to the
  checker, so it silently un-types every root capability — the exact path tests use
  most. (architecture-overview.md §8.)
- **Don't reach for `Generic`/`TypeVar` reflexively** — add it only when a return
  type legitimately varies by implementation.
- **Run the type checker.** Structural typing only protects you if mypy / pyright
  actually runs over the code; `isinstance` alone checks attribute presence, not
  signatures.

## 6. Further reading

- [architecture-overview.md](architecture-overview.md) — the architecture these
  principles serve: L0–L4 layering, route convention, operations discipline, the
  plugin model.
- The four listings in §3 above — read top to bottom they are a complete, runnable
  example of the structure; it takes five minutes.
- [`examples/python-protocols/`](examples/python-protocols/) — the same four files
  as a runnable package, with a README showing how to run and type-check it. Verified
  green (pyright + execution) under Python 3.12.
- The Python typing spec on protocols:
  <https://typing.python.org/en/latest/spec/protocol.html>.
