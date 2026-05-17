# Vitro-BDD Example Migration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate the three implementation examples (sip-telephony, sdwan-digital-twin, cpe-gateway) from `palco-bdd` to `vitro-bdd`, install `vitro` from PyPI per example, remove `LinuxDevice` references from documentation, and verify each example by running its BDD scenarios.

**Architecture:** Each example is fully autonomous with its own `.venv-3.12` created by `uv venv --python 3.12 --seed`. Vitro core comes from PyPI (`pip install vitro`). Companion packages that still import `from palco.*` (`pytest-palco`, `palco-linux-bases`, `palco-commons/packages/*`) come from local editable installs. The local `palco` repo is also installed editably so those companions can resolve their `palco` imports — `vitro` and `palco` are the same code under different names and coexist as separate modules (`import vitro` and `import palco`). Plugin code (`from palco import …`) is rewritten to `from vitro import …`. Directory names `palco_*` → `vitro_*`. Docker compose project names `palco-bdd-*` → `vitro-bdd-*`. Domain strings `*.palco.com` → `*.vitro.com`.

**Tech Stack:** Python 3.12, uv, pytest, pytest-bdd, Docker Compose, vitro (PyPI), pytest-palco / palco-linux-bases / palco-commons / palco (local editable installs from `/home/rjvisser/projects/req-tst/`).

---

## Prerequisites and Constraints

**Companion-package rename status (read first):**

The following packages still use the `palco` name and still import `from palco.*` internally. They have NOT been renamed yet:

- `/home/rjvisser/projects/req-tst/pytest-palco/` (depends on `palco`)
- `/home/rjvisser/projects/req-tst/palco-linux-bases/` (depends on `palco`)
- `/home/rjvisser/projects/req-tst/palco-commons/packages/{palco-bases,palco-templates,palco-operations}/` (likely depend on `palco`)

Because of this, the local `palco` repo must remain installed in each example's venv. The user's instruction "install vitro from PyPI instead of the local repo" is implemented as: **plugin code and the plugin's `pyproject.toml` depend on `vitro` (from PyPI); the companion packages continue to depend on `palco` (local editable). Both packages coexist in the venv.** When pytest-palco, palco-linux-bases, and palco-commons are independently renamed in the future, the palco install can be dropped from each example's venv (separate work, out of scope here).

**Tooling:**

- `uv` must be installed and on `$PATH`. Verify with `uv --version` (expects `0.4+`).
- Docker with the `compose` plugin must be running. Verify with `docker compose version`.
- The local sibling repos must exist at `/home/rjvisser/projects/req-tst/{palco,pytest-palco,palco-linux-bases,palco-commons,testprotocols}`.

**Migration order:**

1. `sip-telephony` first — most populated example with three working feature files. Best validation that the migration recipe works.
2. `sdwan-digital-twin` second — also fully populated, adds testbed-CA generation step.
3. `cpe-gateway` third — currently a skeleton in palco-bdd; only the directory layout and a placeholder README will be carried over.

After each example's tests pass (or are documented as blocked), commit and push before starting the next.

**Symbol rename map (applied across each example):**

| Old | New |
|---|---|
| `palco` (Python package import / pip name) | `vitro` |
| `palco_*` dir name (`palco_config`, `palco_plugins`) | `vitro_*` |
| `from palco import …` / `from palco.X import …` | `from vitro import …` / `from vitro.X import …` |
| `[project.entry-points."palco"]` | `[project.entry-points."vitro"]` |
| pip package name `palco-sip` / `palco-sdwan` | `vitro-sip` / `vitro-sdwan` |
| Domain `sipcenter.palco.com`, `voicemail@sipcenter.palco.com` | `sipcenter.vitro.com`, `voicemail@sipcenter.vitro.com` |
| Docker compose `name:` and `-p` flag `palco-bdd-*` | `vitro-bdd-*` |
| Pytest invocation `--inventory-config palco_config/…` | `--inventory-config vitro_config/…` |
| Pytest fixture `palco_config` (from pytest-palco) | **KEEP AS-IS** — pytest-palco still exports this name; alias only in conftest imports if a `vitro_config` fixture is needed downstream |

**DO NOT rename:**

- `pytest_palco` import path (since the package wasn't renamed)
- `palco_fixtures` module name inside pytest-palco
- `from pytest_palco.palco_fixtures import …` (until pytest-palco is renamed)
- `palco-linux-bases` as a dependency name in plugin pyproject.toml (package not renamed)
- `palco_device_boot()` / `palco_device_configure()` lifecycle hook names — these are pluggy convention strings consumed by `vitro`'s plugin manager. The vitro core entry-point group is `vitro`, but hook function names stay as defined by the framework. Verify against `vitro` source before changing.
- `LinuxDevice` references in code (docstrings/comments) — user said "removed from the code", so leave any remaining mentions in code alone and only touch documentation files (`*.md`).

---

## File Structure Overview

After migration the vitro-bdd tree looks like:

```
vitro-bdd/
├── README.md                     # already migrated
├── LICENSE                       # already migrated
├── .gitignore                    # already migrated
├── docs/
│   └── superpowers/plans/2026-05-17-vitro-bdd-example-migration.md  # this plan
├── examples/
│   ├── sip-telephony/
│   │   ├── README.md
│   │   ├── .venv-3.12/                          # generated, gitignored
│   │   ├── docs/{README,must-fix,testbed-configuration}.md
│   │   ├── vitro_config/{inventory,environment}.json
│   │   ├── vitro_plugins/sip/
│   │   │   ├── pyproject.toml
│   │   │   └── sip_plugin/
│   │   │       ├── __init__.py
│   │   │       └── devices/{kamailio_sip_server,pjsua_phone,_connect,_linux_iface}.py + tests/
│   │   ├── raikou/{docker-compose-sip.yaml,config_sip.json,render-zone.sh,zone/,components/log-collector,tests,logs}
│   │   └── test_suites/{pytest_fw,robot_fw,system_use_cases}
│   ├── sdwan-digital-twin/
│   │   ├── README.md
│   │   ├── .venv-3.12/
│   │   ├── docs/{must-fix,testbed-configuration}.md
│   │   ├── vitro_config/{inventory,environment}.json
│   │   ├── vitro_plugins/sdwan/
│   │   │   ├── pyproject.toml + .mypy.ini
│   │   │   └── sdwan_plugin/{__init__,protocols/,devices/}.py
│   │   ├── raikou/{docker-compose-sdwan.yaml,testbed-ca/generate-certs.sh,components/{log-collector,ssh},logs}
│   │   └── test_suites/{pytest_fw,robot_fw,system_use_cases}
│   └── cpe-gateway/             # skeleton; minimal README placeholder
│       ├── README.md
│       ├── vitro_config/        # empty
│       ├── vitro_plugins/cpe/cpe_plugin/devices/  # empty
│       ├── raikou/components/log-collector/      # empty
│       └── test_suites/pytest_fw/{features,step_defs,unit/test_step_defs}, robot_fw/, system_use_cases/
```

---

## Phase 1: sip-telephony

### Task 1.1: Copy source content from palco-bdd

**Files:**
- Source: `/home/rjvisser/projects/req-tst/palco-bdd/examples/sip-telephony/`
- Dest: `/home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony/`

- [ ] **Step 1: Copy everything except caches and generated content**

```bash
SRC=/home/rjvisser/projects/req-tst/palco-bdd/examples/sip-telephony
DST=/home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony

rsync -av \
  --exclude '__pycache__' \
  --exclude '*.egg-info' \
  --exclude '.venv*' \
  --exclude '.mypy_cache' \
  --exclude '.ruff_cache' \
  --exclude '.pytest_cache' \
  --exclude 'tmp/' \
  --exclude 'raikou/logs/' \
  --exclude 'raikou/zone/' \
  "$SRC/" "$DST/"
```

- [ ] **Step 2: Verify file count**

Run:
```bash
find /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony -type f | wc -l
```
Expected: roughly matches `find $SRC -type f -not -path '*__pycache__*' -not -path '*.egg-info*' | wc -l` (verify by running both).

- [ ] **Step 3: Rename `palco_*` directories**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
git mv palco_config vitro_config 2>/dev/null || mv palco_config vitro_config
git mv palco_plugins vitro_plugins 2>/dev/null || mv palco_plugins vitro_plugins
```

(`git mv` won't work because nothing is staged yet — fall back to `mv`.)

- [ ] **Step 4: Commit the verbatim copy + dir rename**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/sip-telephony
git commit -m "examples/sip-telephony: copy from palco-bdd with palco_* -> vitro_* dir rename"
```

---

### Task 1.2: Rewrite Python imports `palco` → `vitro` in plugin source

**Files:**
- Modify: `examples/sip-telephony/vitro_plugins/sip/sip_plugin/__init__.py`
- Modify: `examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/_connect.py`
- Modify: `examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/_linux_iface.py`
- Modify: `examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/kamailio_sip_server.py`
- Modify: `examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/pjsua_phone.py`

The rewrites only touch `from palco …` / `import palco …` lines. Hook decorator usage stays as `@hookimpl` (the name imported), so only the import line changes.

- [ ] **Step 1: Rewrite imports in `sip_plugin/__init__.py`**

Replace:
```python
from palco import hookimpl
```
With:
```python
from vitro import hookimpl
```

The function definition `def palco_add_devices(...)` is a pluggy hook implementation; the name is dictated by the hook spec in the framework. Check `/home/rjvisser/projects/req-tst/vitro/` for the hook spec name (`grep -rn "hookspec.*add_devices" /home/rjvisser/projects/req-tst/vitro/src/`). If vitro renamed it to `vitro_add_devices`, rename here too. If vitro kept `palco_add_devices`, leave it.

- [ ] **Step 2: Rewrite imports in `devices/_connect.py`**

Replace:
```python
from palco.libraries.connection_factory import connection_factory
from palco.libraries.palco_pexpect import PalcoPexpect
```
With:
```python
from vitro.libraries.connection_factory import connection_factory
from vitro.libraries.vitro_pexpect import VitroPexpect
```

Verify the module path in vitro:
```bash
ls /home/rjvisser/projects/req-tst/vitro/src/vitro/libraries/
```
Expected: confirm files named `connection_factory.py` and `vitro_pexpect.py` exist. If `vitro_pexpect` is still named `palco_pexpect` in vitro, keep the old path. Apply the same logic to all `PalcoPexpect` class-name references in this file (rename to `VitroPexpect` only if the class was renamed in vitro source).

- [ ] **Step 3: Rewrite imports in `devices/_linux_iface.py`**

Same as Step 2 — change `from palco.libraries.palco_pexpect import PalcoPexpect` to its vitro equivalent (`from vitro.libraries.vitro_pexpect import VitroPexpect` if renamed, else keep `palco_pexpect` module path with `from vitro.libraries.palco_pexpect import PalcoPexpect`).

- [ ] **Step 4: Rewrite imports in `devices/kamailio_sip_server.py`**

Replace:
```python
from palco import hookimpl
from palco.devices.base_devices.palco_device import PalcoDevice
from palco.exceptions import SCPConnectionError
```
With (subject to verification of class/module names in vitro source):
```python
from vitro import hookimpl
from vitro.devices.base_devices.vitro_device import VitroDevice
from vitro.exceptions import SCPConnectionError
```
And update all `PalcoDevice` → `VitroDevice` class references in this file (use `grep -n PalcoDevice` first to count occurrences).

If vitro kept the file/class names (`palco_device.py`, `PalcoDevice`), keep them — only change `palco` → `vitro` at the package-root level.

- [ ] **Step 5: Rewrite imports in `devices/pjsua_phone.py`**

Replace:
```python
from palco import hookimpl
from palco.devices.base_devices.palco_device import PalcoDevice
```
With the same renames as Step 4.

- [ ] **Step 6: Update domain strings `sipcenter.palco.com` → `sipcenter.vitro.com`**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
grep -rln 'sipcenter.palco.com\|@sipcenter.palco.com' vitro_plugins/ test_suites/ raikou/
```

Then in each hit:
```bash
sed -i 's/sipcenter\.palco\.com/sipcenter.vitro.com/g' <file>
```

Verify:
```bash
grep -rn 'palco\.com' vitro_plugins/ test_suites/ raikou/   # must return zero hits
```

- [ ] **Step 7: Verify imports compile (syntax-only check)**

Run:
```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
python3.12 -m py_compile vitro_plugins/sip/sip_plugin/__init__.py \
  vitro_plugins/sip/sip_plugin/devices/_connect.py \
  vitro_plugins/sip/sip_plugin/devices/_linux_iface.py \
  vitro_plugins/sip/sip_plugin/devices/kamailio_sip_server.py \
  vitro_plugins/sip/sip_plugin/devices/pjsua_phone.py
```
Expected: no output (success). If `SyntaxError`, fix it. (Import resolution is not validated here — that happens in the venv.)

- [ ] **Step 8: Commit**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/sip-telephony
git commit -m "examples/sip-telephony: rename palco -> vitro in plugin imports and domain strings"
```

---

### Task 1.3: Update plugin `pyproject.toml` (name + entry-point + deps)

**Files:**
- Modify: `examples/sip-telephony/vitro_plugins/sip/pyproject.toml`

- [ ] **Step 1: Rewrite pyproject.toml**

Replace:
```toml
[project]
name = "palco-sip"
version = "0.1.0"
description = "Palco plugin for SIP telephony testing (Kamailio + pjsua)"
requires-python = ">=3.11"
dependencies = [
    "palco",
    "testprotocols",
    "testoperations",
    "palco-linux-bases",
    "pexpect>=4.9",
]

[project.entry-points."palco"]
sip = "sip_plugin"
```
With:
```toml
[project]
name = "vitro-sip"
version = "0.1.0"
description = "Vitro plugin for SIP telephony testing (Kamailio + pjsua)"
requires-python = ">=3.11"
dependencies = [
    "vitro",
    "testprotocols",
    "testoperations",
    "palco-linux-bases",
    "pexpect>=4.9",
]

[project.entry-points."vitro"]
sip = "sip_plugin"
```

Note: `palco-linux-bases` stays as-is (package not renamed yet). The plugin's runtime imports for Linux-base classes go through `palco-linux-bases`, which itself imports `from palco.*`. This works because `palco` is also installed in the venv (see Phase 1, Task 1.6).

- [ ] **Step 2: Verify TOML parses**

```bash
python3.12 -c "import tomllib; tomllib.load(open('/home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony/vitro_plugins/sip/pyproject.toml','rb'))"
```
Expected: no output.

- [ ] **Step 3: Commit**

```bash
git add examples/sip-telephony/vitro_plugins/sip/pyproject.toml
git commit -m "examples/sip-telephony: update plugin pyproject to vitro-sip with vitro dep"
```

---

### Task 1.4: Update conftest, step_defs, and unit test references

**Files:**
- Modify: `examples/sip-telephony/test_suites/pytest_fw/conftest.py`
- Modify: `examples/sip-telephony/test_suites/pytest_fw/unit/conftest.py`
- Modify: `examples/sip-telephony/test_suites/pytest_fw/step_defs/sip_phone_steps.py`
- Modify: `examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/tests/test_kamailio_sip_server.py`
- Modify: `examples/sip-telephony/vitro_plugins/sip/sip_plugin/devices/tests/test_pjsua_phone.py`

These files reference `pytest_palco` (not renamed; keep) AND `sipcenter.palco.com` domain strings (rename to vitro.com).

- [ ] **Step 1: Verify pytest-palco imports stay unchanged**

Run:
```bash
grep -n 'pytest_palco\|palco_fixtures\|palco_config' /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony/test_suites/pytest_fw/conftest.py
```
Expected output (UNCHANGED — `pytest_palco` is the package name, still palco):
```
from pytest_palco.palco_fixtures import (bf_context, device_manager, palco_config)
__all__ = ["bf_context", "device_manager", "palco_config"]
```

If a future plan renames `pytest-palco` → `pytest-vitro`, this file changes. For now, leave it alone.

- [ ] **Step 2: Rewrite domain strings in tests**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
grep -rln 'sipcenter\.palco\.com' test_suites/ vitro_plugins/sip/sip_plugin/devices/tests/ \
  | xargs -r sed -i 's/sipcenter\.palco\.com/sipcenter.vitro.com/g'
```

- [ ] **Step 3: Verify no `.palco.com` strings remain**

```bash
grep -rn 'palco\.com' /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony/
```
Expected: zero hits.

- [ ] **Step 4: Commit**

```bash
git add examples/sip-telephony/test_suites examples/sip-telephony/vitro_plugins
git commit -m "examples/sip-telephony: rename palco.com domain to vitro.com in tests"
```

---

### Task 1.5: Update README, docs, docker-compose, and config paths

**Files:**
- Modify: `examples/sip-telephony/README.md`
- Modify: `examples/sip-telephony/docs/README.md`
- Modify: `examples/sip-telephony/docs/must-fix.md`
- Modify: `examples/sip-telephony/docs/testbed-configuration.md`
- Modify: `examples/sip-telephony/raikou/docker-compose-sip.yaml`

- [ ] **Step 1: Apply rename map to README.md**

For each `examples/sip-telephony/README.md` reference, replace:

| Old | New |
|---|---|
| `(Palco Example)` | `(Vitro Example)` |
| `Palco BDD` | `Vitro BDD` |
| `palco-bdd` | `vitro-bdd` |
| `palco_config/` | `vitro_config/` |
| `palco_plugins/` | `vitro_plugins/` |
| `palco-sip` (pkg) | `vitro-sip` |
| `docker compose -p palco-bdd-sip` | `docker compose -p vitro-bdd-sip` |
| `name: palco-bdd-sip` | `name: vitro-bdd-sip` |
| `sipcenter.palco.com` | `sipcenter.vitro.com` |
| `palco-commons: packages/palco-operations/...` | KEEP AS-IS (palco-commons not renamed) |
| `palco-commons: packages/palco-templates/...` | KEEP AS-IS |
| install path `uv pip install -e /path/to/palco` | **REPLACE BLOCK** — see Step 2 below |
| install path `uv pip install -e /path/to/pytest-palco` | KEEP AS-IS |

- [ ] **Step 2: Rewrite the "Quick Start" install block in README.md**

The current block (~lines 15-27 of `examples/sip-telephony/README.md`):
```bash
# 1. Create the venv
uv venv --python 3.12 --seed .venv-3.12
source .venv-3.12/bin/activate

# 2. Install palco, pytest-palco, palco-commons (>=0.2.0 for SipServer/SipPhone
#    v0.2.0 abstract methods), and the SIP plugin
uv pip install -e /path/to/palco
uv pip install -e /path/to/pytest-palco
uv pip install -e /path/to/palco-commons/packages/palco-templates  # >=0.2.0
uv pip install -e /path/to/palco-commons/packages/palco-bases
uv pip install -e /path/to/palco-commons/packages/palco-operations
uv pip install -e palco_plugins/sip/
uv pip install "pytest-bdd>=8.1" pytest pexpect requests
```

Becomes:
```bash
# 1. Create the venv
uv venv --python 3.12 --seed .venv-3.12
source .venv-3.12/bin/activate

# 2. Install vitro from PyPI; companion packages (pytest-palco, palco-commons,
#    palco-linux-bases) and local palco still come from sibling clones until
#    they are independently renamed. palco and vitro coexist as separate
#    packages in the venv.
uv pip install vitro
uv pip install -e /path/to/palco
uv pip install -e /path/to/pytest-palco
uv pip install -e /path/to/palco-commons/packages/palco-templates  # >=0.2.0
uv pip install -e /path/to/palco-commons/packages/palco-bases
uv pip install -e /path/to/palco-commons/packages/palco-operations
uv pip install -e /path/to/palco-linux-bases   # for LinuxDevice-based glue (referenced by other plugins; sip plugin imports nothing from it directly)
uv pip install -e vitro_plugins/sip/
uv pip install "pytest-bdd>=8.1" pytest pexpect requests

# 3. Start the testbed
docker compose -p vitro-bdd-sip -f raikou/docker-compose-sip.yaml up -d

# 4. Run tests
pytest test_suites/pytest_fw/ \
    --board-name sip-telephony \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json
```

- [ ] **Step 3: Apply rename map and remove `LinuxDevice` from `docs/*.md`**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
for f in docs/README.md docs/must-fix.md docs/testbed-configuration.md; do
  sed -i \
    -e 's|palco_config|vitro_config|g' \
    -e 's|palco_plugins|vitro_plugins|g' \
    -e 's|palco-bdd|vitro-bdd|g' \
    -e 's|palco-sip|vitro-sip|g' \
    -e 's|sipcenter\.palco\.com|sipcenter.vitro.com|g' \
    "$f"
done
```

Then **read each file and remove or rewrite any `LinuxDevice` references**. Per user: "use of LinuxDevice has been removed from the code but still needs to be removed from the documentation." Remove sentences/sections that describe LinuxDevice as the base or substrate. If a paragraph becomes meaningless without the LinuxDevice reference, drop it. If it can be rewritten in framework-neutral terms, do so.

Run after edits:
```bash
grep -in 'linuxdevice' docs/*.md
```
Expected: zero hits.

- [ ] **Step 4: Update `raikou/docker-compose-sip.yaml`**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
sed -i \
  -e 's|name: palco-bdd-sip|name: vitro-bdd-sip|g' \
  -e 's|docker compose -p palco-bdd-sip|docker compose -p vitro-bdd-sip|g' \
  -e 's|SIP_DOMAIN=sipcenter\.palco\.com|SIP_DOMAIN=sipcenter.vitro.com|g' \
  raikou/docker-compose-sip.yaml
```

Verify:
```bash
grep -n 'palco' raikou/docker-compose-sip.yaml
```
Expected: zero hits.

- [ ] **Step 5: Final sweep for stray `palco` references**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
grep -rln 'palco' --include='*.md' --include='*.yaml' --include='*.yml' --include='*.toml' --include='*.json' --include='*.py'
```

Allowed remaining hits (DO NOT change):
- `from pytest_palco.palco_fixtures import …` in conftest files
- `palco_config` as a fixture name imported from pytest_palco
- `palco-linux-bases`, `palco-commons`, `palco-templates`, `palco-bases`, `palco-operations`, `pytest-palco` package names in dependency lists / docs
- `/path/to/palco` install paths in README install block (refers to the still-local palco repo)
- `palco_device_boot()` / `palco_device_configure()` hook names (verify with vitro hookspec)

For any unexpected hit, decide individually whether to rename. Re-run the grep after fixes.

- [ ] **Step 6: Commit**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/sip-telephony
git commit -m "examples/sip-telephony: update README/docs/compose/configs (vitro rename, LinuxDevice removed from docs)"
```

---

### Task 1.6: Create venv and install dependencies

**Files:**
- Create: `examples/sip-telephony/.venv-3.12/` (gitignored — verify it's already in `.gitignore`)

- [ ] **Step 1: Verify `.venv-3.12` is gitignored**

```bash
grep -n 'venv\|.venv' /home/rjvisser/projects/req-tst/vitro-bdd/.gitignore
```
Expected: a line that matches `.venv*` or `.venv-*`. If missing, add `.venv-*/` to `.gitignore` and commit separately.

- [ ] **Step 2: Create venv with uv and the `--seed` option**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
uv venv --python 3.12 --seed .venv-3.12
```

Expected output: "Created virtualenv at: .venv-3.12" plus seed packages (`pip`, `setuptools`, `wheel`) installed. Verify:
```bash
.venv-3.12/bin/python --version    # Python 3.12.x
.venv-3.12/bin/pip --version       # pip x.y from .venv-3.12/lib/python3.12/site-packages/pip
```

- [ ] **Step 3: Install vitro from PyPI**

```bash
.venv-3.12/bin/uv pip install vitro
```

Verify:
```bash
.venv-3.12/bin/python -c "import vitro; print(vitro.__file__)"
```
Expected: a path inside `.venv-3.12/lib/python3.12/site-packages/vitro/__init__.py`.

If this fails with "no matching distribution", report — the vitro PyPI publication may not have completed.

- [ ] **Step 4: Install local sibling packages editably**

```bash
SIBLINGS=/home/rjvisser/projects/req-tst
.venv-3.12/bin/uv pip install -e "$SIBLINGS/palco"
.venv-3.12/bin/uv pip install -e "$SIBLINGS/pytest-palco"
.venv-3.12/bin/uv pip install -e "$SIBLINGS/palco-commons/packages/palco-templates"
.venv-3.12/bin/uv pip install -e "$SIBLINGS/palco-commons/packages/palco-bases"
.venv-3.12/bin/uv pip install -e "$SIBLINGS/palco-commons/packages/palco-operations"
.venv-3.12/bin/uv pip install -e "$SIBLINGS/palco-linux-bases"
.venv-3.12/bin/uv pip install -e "$SIBLINGS/testprotocols"
```

Verify each:
```bash
.venv-3.12/bin/python -c "import palco, pytest_palco, palco_linux_bases, testprotocols; print('ok')"
```
Expected: `ok`. If any fails, capture the traceback and stop.

- [ ] **Step 5: Install the local plugin and test runtime deps**

```bash
.venv-3.12/bin/uv pip install -e vitro_plugins/sip/
.venv-3.12/bin/uv pip install "pytest-bdd>=8.1" pytest pexpect requests
```

Verify plugin is registered against vitro's entry-point group:
```bash
.venv-3.12/bin/python -c "from importlib.metadata import entry_points; print([ep.name for ep in entry_points(group='vitro')])"
```
Expected output includes `sip` (and possibly `core`, `booting`, `no_reservation` from vitro itself).

- [ ] **Step 6: Snapshot the venv for reproducibility (no commit — venv is gitignored)**

```bash
.venv-3.12/bin/uv pip freeze > /tmp/sip-venv-freeze.txt
head -30 /tmp/sip-venv-freeze.txt
```

Note the versions of `vitro`, `palco`, `pytest-palco`. No commit — this is a sanity check.

---

### Task 1.7: Run BDD scenarios

**Files:**
- Run: `examples/sip-telephony/test_suites/pytest_fw/`

- [ ] **Step 1: Bring up the docker compose testbed**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
docker compose -p vitro-bdd-sip -f raikou/docker-compose-sip.yaml up -d
```

Wait ~10 seconds, then verify containers are healthy:
```bash
docker compose -p vitro-bdd-sip ps
```
Expected: 6 containers in `Up` state — `sip-dns`, `sipcenter`, `voicemail`, `phone1`, `phone2`, `phone3`, plus `log-collector`.

If a container is in `Restarting` or `Exit 1`, capture `docker compose -p vitro-bdd-sip logs <service>` and stop to diagnose.

- [ ] **Step 2: Run the full pytest suite**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sip-telephony
.venv-3.12/bin/pytest test_suites/pytest_fw/ \
    --board-name sip-telephony \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    -v 2>&1 | tee /tmp/sip-pytest.log
```

Expected: 9 scenarios collected and run (UC-SIP-01: 6, UC-SIP-02: 1, UC-SIP-03: 2). All should `PASSED` if the testbed is healthy.

Common failure modes:
- **Import error referencing `palco.*`** — a plugin file was missed in Task 1.2. Re-grep and fix.
- **Plugin not discovered** — entry-point group mismatch. Recheck `[project.entry-points."vitro"]` in `vitro_plugins/sip/pyproject.toml` and reinstall: `.venv-3.12/bin/uv pip install -e vitro_plugins/sip/ --reinstall`.
- **SIP container not registered** — usually a docker-compose timing issue. Re-run pytest after `sleep 5`.

- [ ] **Step 3: Run the unit tests for step definitions**

```bash
.venv-3.12/bin/pytest test_suites/pytest_fw/unit/ -v 2>&1 | tee /tmp/sip-unit.log
.venv-3.12/bin/pytest vitro_plugins/sip/sip_plugin/devices/tests/ -v 2>&1 | tee /tmp/sip-device-unit.log
```
Expected: all tests `PASSED`. These don't require the docker testbed.

- [ ] **Step 4: Capture results and tear down**

```bash
docker compose -p vitro-bdd-sip down -v
```

If all three pytest invocations passed, mark sip-telephony as successfully migrated. If anything failed, capture the failing tracebacks and stop the plan — re-evaluate the rename map.

- [ ] **Step 5: Commit any final fixes from test diagnosis**

If Step 2 surfaced any code adjustments, commit them now:
```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git status
git add -p examples/sip-telephony  # interactive review
git commit -m "examples/sip-telephony: fixes from initial test run"
```

---

## Phase 2: sdwan-digital-twin

Repeat the Phase 1 recipe with the changes called out below. The structure is parallel; only example-specific deltas are listed.

### Task 2.1: Copy source content from palco-bdd

Same as Task 1.1 but for `sdwan-digital-twin`. Additional rsync exclude:
```
--exclude 'raikou/testbed-ca/pki/'  # cert outputs; regenerated locally
```

Commit:
```bash
git commit -m "examples/sdwan-digital-twin: copy from palco-bdd with palco_* -> vitro_* dir rename"
```

### Task 2.2: Rewrite Python imports

Six device files plus plugin `__init__.py`. Apply the same `from palco …` → `from vitro …` rules from Task 1.2. The full list of source files:

- `vitro_plugins/sdwan/sdwan_plugin/__init__.py`
- `vitro_plugins/sdwan/sdwan_plugin/devices/_connect.py`
- `vitro_plugins/sdwan/sdwan_plugin/devices/_linux_iface.py`
- `vitro_plugins/sdwan/sdwan_plugin/devices/sdwan_router.py`
- `vitro_plugins/sdwan/sdwan_plugin/devices/traffic_generator.py`
- `vitro_plugins/sdwan/sdwan_plugin/devices/traffic_controller.py`
- `vitro_plugins/sdwan/sdwan_plugin/devices/qoe_client.py`
- `vitro_plugins/sdwan/sdwan_plugin/devices/streaming_server.py`
- `test_suites/pytest_fw/conftest.py`

Also rewrite the `conftest.py` import in `test_suites/pytest_fw/`. The current import is:
```python
from pytest_palco.palco_fixtures import (bf_context, device_manager, palco_config)
```
This stays as-is (pytest-palco not renamed). Verify with grep and skip if unchanged.

Verify with `py_compile` as in Task 1.2 Step 7.

### Task 2.3: Update plugin `pyproject.toml`

Same as Task 1.3 but for `vitro_plugins/sdwan/pyproject.toml`:

- `name = "palco-sdwan"` → `name = "vitro-sdwan"`
- `description = "Palco plugin for SD-WAN digital twin testing"` → `"Vitro plugin for SD-WAN digital twin testing"`
- `dependencies` first entry `"palco"` → `"vitro"`
- `[project.entry-points."palco"]` → `[project.entry-points."vitro"]`
- Keep `playwright`, `httpx`, `testprotocols`, `palco-linux-bases`, `testoperations` as-is.

### Task 2.4: Update README, docs, docker-compose

Files:
- `examples/sdwan-digital-twin/README.md`
- `examples/sdwan-digital-twin/docs/must-fix.md`
- `examples/sdwan-digital-twin/docs/testbed-configuration.md`
- `examples/sdwan-digital-twin/raikou/docker-compose-sdwan.yaml`

Apply the rename map. The README install block follows the same pattern as Task 1.5 Step 2 but with these specifics:
- `uv pip install -e vitro_plugins/sdwan/` (not sip)
- Add a step before docker compose up:
  ```bash
  (cd raikou/testbed-ca && ./generate-certs.sh)
  ```
- Docker compose project: `vitro-bdd-sdwan`
- Pytest invocation: `--board-name sdwan-digital-twin`
- Feature files: 3 (`WAN Failover Maintains Application Continuity.feature`, `Remote Worker Accesses Cloud Application.feature`, `QoS Priority Under WAN Contention.feature`)

Remove `LinuxDevice` from docs (must-fix.md, testbed-configuration.md). Code comments that still mention LinuxDevice stay (per user: only docs need cleanup).

### Task 2.5: Create venv and install dependencies

Same as Task 1.6. Plugin install line is `.venv-3.12/bin/uv pip install -e vitro_plugins/sdwan/`.

Additional dependency for sdwan: `playwright` browsers may need to be installed for the QoE client. Check `vitro_plugins/sdwan/sdwan_plugin/devices/qoe_client.py` for `playwright.sync_api` usage. If present, run:
```bash
.venv-3.12/bin/playwright install chromium
```

### Task 2.6: Generate testbed CA

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin/raikou/testbed-ca
./generate-certs.sh
ls pki/ca.crt pki/private/ca.key   # both must exist
```

### Task 2.7: Bring up testbed and run BDD scenarios

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
docker compose -p vitro-bdd-sdwan -f raikou/docker-compose-sdwan.yaml up -d
docker compose -p vitro-bdd-sdwan ps    # expect 13 services Up
```

Wait ~30s for the SD-WAN router (FRR + StrongSwan) and traffic controllers to converge, then:
```bash
.venv-3.12/bin/pytest test_suites/pytest_fw/ \
    --board-name sdwan-digital-twin \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    -v 2>&1 | tee /tmp/sdwan-pytest.log
```

Expected: 3 feature scenarios pass. If failures, diagnose as in Task 1.7 Step 2.

Tear down:
```bash
docker compose -p vitro-bdd-sdwan down -v
```

Commit any test-driven fixes.

---

## Phase 3: cpe-gateway (skeleton)

**The palco-bdd cpe-gateway directory is empty (template only).** It has no plugin code, no features, no tests. The vitro-bdd directory skeleton was already created in the initial scaffolding (Task in earlier conversation) with `vitro_config/`, `vitro_plugins/cpe/cpe_plugin/devices/`, etc.

### Task 3.1: Add a placeholder README documenting the planned state

**Files:**
- Create: `examples/cpe-gateway/README.md`

- [ ] **Step 1: Write placeholder README**

```markdown
# CPE Gateway (Vitro Example) — *planned*

This example is a placeholder. The directory layout follows the standard
vitro-bdd example structure but no plugin code, BDD features, or docker-compose
testbed have been populated yet.

## Planned Scope

The subscriber's primary connection point and local network management.
Target devices: DOCSIS modems, fiber ONTs, Wi-Fi routers, fixed-wireless
gateways. Action categories:

- CPE management (reboot, uptime, factory reset)
- Wi-Fi controller (SSID, radio stats, client steering)
- LAN services (DHCP server, NAT, firewall, port forwarding)
- TR-069 / ACS (connection requests, RPC issuance, Inform handling)

## Bringing this example online

Follow the recipe in `examples/sip-telephony/README.md` or
`examples/sdwan-digital-twin/README.md`. Populate:

1. `vitro_plugins/cpe/cpe_plugin/devices/` — device drivers
2. `vitro_plugins/cpe/pyproject.toml` — plugin manifest
3. `raikou/docker-compose-cpe.yaml` — testbed services
4. `vitro_config/{inventory,environment}.json` — device inventory + env
5. `test_suites/pytest_fw/features/*.feature` — BDD scenarios
6. `test_suites/pytest_fw/step_defs/*.py` — step definitions
7. `test_suites/system_use_cases/*.md` — system use cases driving the features
```

- [ ] **Step 2: Commit**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/cpe-gateway/README.md
git commit -m "examples/cpe-gateway: add placeholder README marking example as planned"
```

No venv is created and no tests are run — the skeleton has nothing to test.

---

## Phase 4: Top-level cleanup

### Task 4.1: Verify top-level README install instructions are consistent

The top-level `README.md` (already committed) names dependencies `vitro`, `testprotocols`, `vitro-linux-bases`, `pytest-vitro`. These last two do not exist yet. The per-example READMEs (from Tasks 1.5 and 2.4) document the actual install set with both palco and vitro available.

- [ ] **Step 1: Reconcile top-level README installation section**

Read `README.md` at the repo root. Lines 152-160 currently read:
```
- A local clone of `vitro`, `testprotocols`, `vitro-linux-bases`, and
  `pytest-vitro`, installed in editable mode into the example's virtualenv
```

Edit to:
```
- `vitro` from PyPI (`pip install vitro`)
- A local clone of `palco`, `pytest-palco`, `palco-linux-bases`, `palco-commons`,
  and `testprotocols`, installed editably into the example's virtualenv. These
  companion packages still import from the `palco` namespace and will be
  renamed in a separate pass.
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "README: reconcile install instructions with actual palco/vitro coexistence"
```

### Task 4.2: Push everything

```bash
git push origin main
```
(User runs this themselves; auto-mode classifier blocks pushes to main from the assistant.)

---

## Acceptance Criteria

- `examples/sip-telephony/` populates with renamed source, has a working `.venv-3.12`, and `pytest test_suites/pytest_fw/` passes all 9 scenarios.
- `examples/sdwan-digital-twin/` populates with renamed source, has a working `.venv-3.12` (plus playwright if needed), generates a testbed CA, and `pytest test_suites/pytest_fw/` passes all 3 scenarios.
- `examples/cpe-gateway/` has a placeholder README.
- No `palco.com` domain strings remain in any example.
- No `LinuxDevice` references remain in `*.md` documentation across the repo.
- Top-level README matches actual install instructions.
- All commits pushed to `origin/main`.

---

## Risks and Known Gotchas

1. **`vitro` PyPI publication may be incomplete.** If `pip install vitro` fails, the plan stops. Verify by `pip index versions vitro` before starting. Fallback: install vitro from local `/home/rjvisser/projects/req-tst/vitro/` with `uv pip install -e /path/to/vitro`.

2. **Hook function name `palco_add_devices`.** The pluggy hook name is dictated by vitro's hookspec. Before renaming to `vitro_add_devices`, confirm with `grep -rn 'hookspec.*add_devices' /home/rjvisser/projects/req-tst/vitro/`. Wrong rename here = silent plugin discovery failure (tests fail with "no devices configured").

3. **`PalcoDevice` / `PalcoPexpect` class names in vitro.** If vitro renamed `palco_device.py` → `vitro_device.py` and `PalcoDevice` → `VitroDevice`, the plugin imports must use the new names. If vitro kept the old names under the new package, keep the old class/module names too. Verify with `find /home/rjvisser/projects/req-tst/vitro/src -name '*device*.py'`.

4. **palco and vitro both installed in the venv.** This is intentional during the transition. The plugin code uses vitro; pytest-palco/palco-linux-bases/palco-commons still use palco. Both are the same code under different names, so memory cost is 2x. Acceptable.

5. **Docker compose teardown leaves volumes if `-v` is omitted.** Each phase includes `down -v` to clean cert artifacts and logs. Skip `-v` if you want to inspect logs after a failed run.

6. **`raikou/zone/` and `raikou/testbed-ca/pki/` are gitignored content.** The rsync excludes these — they regenerate on first run. If a test fails on missing certs/zones, run `render-zone.sh` or `generate-certs.sh` manually.

7. **pytest-bdd version pin (`>=8.1`).** SIP feature files use parametrized scenarios introduced in pytest-bdd 8. Lower versions silently skip scenarios. Pin in the install command.
