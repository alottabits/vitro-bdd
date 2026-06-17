# Worked example — `typing.Protocol` in the vitro structure

This is the runnable companion to
[`docs/architecture/python-protocols.md`](../../python-protocols.md). The four files
under `acs_demo/` are the exact listings from §3 of that primer — a TR-069 ACS
device modelled across the framework's four layers. *(An **ACS** — Auto
Configuration Server — is the server CPEs phone home to under TR-069; `gpv` / `spv`
are its "get / set parameter value" calls. The domain is incidental — only the
shape matters.)*

```
acs_demo/
├── protocols/tr069.py     # 1. CONTRACTS  — capability + device protocols
├── operations/tr_069.py   # 2. OPERATIONS — logic typed against the contracts
├── my_device.py           # 3. DRIVER     — a concrete device that satisfies them
└── test_device.py         # 4. TEST       — drives the operation via the protocol
```

It is **documentation, not a test suite.** It is intentionally isolated from the
real runners (see "Isolation" below).

## Run it

It is stdlib-only, so any Python ≥ 3.10 runs it — for example one of the example
virtualenvs (`examples/<name>/.venv-3.12/bin/python`). From this directory:

```bash
cd docs/architecture/examples/python-protocols
python -m acs_demo.test_device   # exits 0; the assert passes
```

It is a package, so it must be run with `python -m` (the listings use
package-relative imports). Running `acs_demo/test_device.py` directly will fail with
"attempted relative import with no known parent package" — that is expected.

## Type-check it

The primer's central claim is that static type checking is the load-bearing
conformance guarantee, so the example is kept clean under a type checker (pyright or
mypy):

```bash
cd docs/architecture/examples/python-protocols
python -m pyright acs_demo      # 0 errors, 0 warnings
```

Try breaking it to see the guarantee work: change `gpv` in `my_device.py` to return
an `int`, and pyright fails at the slot assignment in `_Gui` / `_Api` — the impl no
longer satisfies `_P_Tr069server`.

## Why the default-route alias is assigned explicitly

`my_device.py` aliases the default route with a plain, typed assignment:

```python
self.tr_069_server = self.api.tr_069_server   # self.api.tr_069_server is _P_Tr069server
```

This is deliberate, and it is the pattern production drivers should follow. The
tempting alternative — resolving the route dynamically from a `default_route`
string with `getattr(self, self.default_route)` — returns a value the type checker
sees as `Any`, so the aliased root capability (`self.tr_069_server`) loses its type
and pyright can no longer verify it. Because static type checking is the
load-bearing conformance guarantee here — the whole point of this example — the
alias is assigned against the **typed** route holder (`self.api`) so the root
attribute stays checkable end to end.

You can confirm it the same way as the break-it demo above: the explicit
`self.api.tr_069_server` assignment is re-verified by pyright, whereas a
`getattr`-based alias would pass pyright silently even if the capability were
missing or misshapen at the root. See
[`architecture-overview.md`](../../architecture-overview.md) §8, "Explicit default-route
aliasing", for the full rationale.

## Isolation from the real test runners

`test_device.py` is named to mirror real test-suite layout, which means a repo-root
`pytest` run would otherwise try to import it during collection and fail on its
relative imports. Two things prevent any interference:

1. There is no repo-root pytest config. Each example runs its own suite from
   `examples/<name>/test_suites/pytest_fw/` (its own `pytest.ini`), so the real
   runners never recurse into `docs/`.
2. The `conftest.py` in this directory sets `collect_ignore` /
   `collect_ignore_glob` so that even a stray repo-root `pytest` ignores everything
   here.
