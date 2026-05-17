# Port sdwan-digital-twin from palco-bdd to vitro-bdd Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Copy `examples/sdwan-digital-twin/` from palco-bdd to vitro-bdd, applying the `palco`→`vitro` rename consistently, dropping obsolete `palco-commons` / `palco-linux-bases` references, and verifying with the BDD scenarios.

**Architecture:** Clean transfer (no git history preserved). Source files are rewritten in place after `rsync` so import paths, class names, hookspec names, fixture names, directory names, package names, and the docker-compose project name all reflect the vitro family. The plugin's only Python dependencies become `vitro` (PyPI), `testprotocols` (local editable, `packages/testprotocols`), `testoperations` (local editable, `packages/testoperations`), `pytest-vitro` (local editable via the `vitro` branch of `pytest-palco`), plus `pytest-bdd`, `playwright`, and `httpx`. `palco-linux-bases` and `palco-commons` are gone from both manifest and code. BDD verification: 3 feature files, ~9 scenarios, against a docker-compose stack of 14 services with a testbed CA generated locally.

**Tech Stack:** Python 3.12, uv, pytest, pytest-bdd, pytest-vitro (placeholder), vitro (PyPI), testprotocols + testoperations (local editable), Docker Compose, Playwright (Chromium), iperf3, FRR + StrongSwan in containers.

---

## Prerequisites

- `uv` >= 0.4 on `$PATH` (`uv --version`).
- Docker with the `compose` plugin (`docker compose version`).
- Local sibling repos at expected paths:
  - `/home/rjvisser/projects/req-tst/vitro/` (the `vitro` PyPI package; PyPI install also works)
  - `/home/rjvisser/projects/req-tst/testprotocols/packages/{testprotocols,testoperations}/`
  - `/home/rjvisser/projects/req-tst/pytest-palco/` **must be on the `vitro` branch** (provides `pytest-vitro` placeholder). Verify with `cd /home/rjvisser/projects/req-tst/pytest-palco && git branch --show-current` → expected: `vitro`.
- The destination skeleton directories already exist at `/home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin/` from the initial scaffolding. Tasks below treat the skeleton as a clean slate and overwrite it.

---

## Symbol Rename Map

| Old | New | Notes |
|---|---|---|
| `palco_config/` (directory) | `vitro_config/` | inventory + environment JSONs |
| `palco_plugins/` (directory) | `vitro_plugins/` | plugin tree |
| `palco-sdwan` (pip pkg name in plugin pyproject) | `vitro-sdwan` | |
| `[project.entry-points."palco"]` | `[project.entry-points."vitro"]` | plugin manifest |
| `dependencies = ["palco", ...]` | `dependencies = ["vitro", ...]` | drop `palco-linux-bases` entirely |
| `from palco import hookimpl` | `from vitro import hookimpl` | |
| `from palco.devices.base_devices.palco_device import PalcoDevice` | `from vitro.devices.base_devices.vitro_device import VitroDevice` | |
| `from palco.libraries.palco_pexpect import PalcoPexpect` | `from vitro.libraries.vitro_pexpect import VitroPexpect` | |
| `from palco.libraries.palco_config import PalcoConfig` | `from vitro.libraries.vitro_config import VitroConfig` | |
| `from palco.libraries.device_manager import DeviceManager` | `from vitro.libraries.device_manager import DeviceManager` | module unchanged |
| `from palco.libraries.connection_factory import connection_factory` | `from vitro.libraries.connection_factory import connection_factory` | module unchanged |
| `class X(PalcoDevice)` | `class X(VitroDevice)` | 5 device classes |
| `PalcoPexpect` (class refs) | `VitroPexpect` | inside files |
| `def palco_device_boot(...)` | `def vitro_device_boot(...)` | 5 sites |
| `def palco_device_configure(...)` | `def vitro_device_configure(...)` | 5 sites |
| `from pytest_palco.palco_fixtures import (bf_context, device_manager, palco_config)` | `from pytest_vitro.vitro_fixtures import (bf_context, device_manager, vitro_config)` | |
| Fixture name `palco_config` (only in this conftest/step_defs context — pytest-vitro renamed it) | `vitro_config` | NOTE: leave `bf_context` and `device_manager` unchanged |
| Docker compose `name: palco-bdd-sdwan` | `name: vitro-bdd-sdwan` | |
| `docker compose -p palco-bdd-sdwan` (in README/docs) | `docker compose -p vitro-bdd-sdwan` | |
| `pytest-palco` (README install lines) | `pytest-vitro` | |

**Do NOT rename:**
- `testprotocols.devices.*` / `testprotocols.models.*` / `testoperations.*` imports — these stay as-is (testprotocols is unchanged).
- The `linux_*` device-type strings in `palco_add_devices` return dict (`linux_sdwan_router`, etc.) — they are the inventory `type` keys; only the **hookimpl function name** wraps them and that name is `palco_add_devices` → `vitro_add_devices`.
- `LinuxDevice` mentions in code (docstrings/comments only). Remove `LinuxDevice` mentions only from `.md` documentation.
- `bf_context` fixture name (legacy boardfarm naming, retained by pytest-vitro placeholder).

---

## File Structure (destination after migration)

```
vitro-bdd/examples/sdwan-digital-twin/
├── README.md                                       # rewritten Quick Start
├── .venv-3.12/                                     # generated, gitignored
├── docs/{must-fix,testbed-configuration}.md
├── vitro_config/{inventory,environment}.json
├── vitro_plugins/sdwan/
│   ├── pyproject.toml                              # name=vitro-sdwan, deps drop palco-linux-bases
│   ├── .mypy.ini
│   └── sdwan_plugin/
│       ├── __init__.py                             # imports & hookimpl renamed
│       ├── protocols/streaming.py
│       └── devices/
│           ├── __init__.py
│           ├── _connect.py
│           ├── _linux_iface.py
│           ├── sdwan_router.py                     # VitroDevice + vitro_device_*
│           ├── traffic_generator.py
│           ├── traffic_controller.py
│           ├── qoe_client.py
│           └── streaming_server.py
├── raikou/
│   ├── docker-compose-sdwan.yaml                   # name: vitro-bdd-sdwan
│   ├── config_sdwan.json
│   ├── testbed-ca/generate-certs.sh                # unchanged
│   ├── components/{log-collector,ssh}/
│   └── logs/                                       # gitignored
└── test_suites/
    ├── pytest_fw/
    │   ├── pytest.ini
    │   ├── conftest.py                             # pytest_vitro imports
    │   ├── test_sdwan.py
    │   ├── features/*.feature                      # 3 files
    │   ├── step_defs/{__init__,sdwan_steps}.py
    │   └── unit/{conftest,__init__}.py + test_step_defs/{__init__,test_sdwan_steps}.py
    ├── robot_fw/                                   # empty placeholder
    └── system_use_cases/UC-SDWAN-*.md              # 3 docs
```

---

## Task 1: Verify prerequisites

**Files:** none modified.

- [ ] **Step 1: Check pytest-palco is on the `vitro` branch**

Run:
```bash
cd /home/rjvisser/projects/req-tst/pytest-palco && git branch --show-current
```
Expected: `vitro`. If `main`, run `git checkout vitro`. If the `vitro` branch doesn't exist, STOP — re-create it per the earlier plan; this plan depends on the placeholder.

- [ ] **Step 2: Check uv + docker available**

Run:
```bash
uv --version && docker compose version
```
Expected: both report a version.

- [ ] **Step 3: Check sibling repos exist**

Run:
```bash
test -d /home/rjvisser/projects/req-tst/testprotocols/packages/testprotocols && \
test -d /home/rjvisser/projects/req-tst/testprotocols/packages/testoperations && \
test -d /home/rjvisser/projects/req-tst/vitro && \
echo "siblings present"
```
Expected: `siblings present`.

No commit — verification only.

---

## Task 2: Copy source verbatim

**Files:**
- Source: `/home/rjvisser/projects/req-tst/palco-bdd/examples/sdwan-digital-twin/`
- Dest: `/home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin/`

- [ ] **Step 1: Wipe the destination skeleton**

```bash
rm -rf /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
mkdir -p /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
```

- [ ] **Step 2: rsync source → dest, excluding caches and generated content**

```bash
SRC=/home/rjvisser/projects/req-tst/palco-bdd/examples/sdwan-digital-twin
DST=/home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin

rsync -av \
  --exclude '__pycache__' \
  --exclude '*.egg-info' \
  --exclude '.venv*' \
  --exclude '.mypy_cache' \
  --exclude '.ruff_cache' \
  --exclude '.pytest_cache' \
  --exclude 'tmp/' \
  --exclude 'raikou/logs/' \
  --exclude 'raikou/testbed-ca/pki/' \
  "$SRC/" "$DST/"
```

- [ ] **Step 3: Verify the tree**

Run:
```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin && find . -type d | sort | head -30
```
Expected (still palco-named at this point):
```
.
./docs
./palco_config
./palco_plugins
./palco_plugins/sdwan
./palco_plugins/sdwan/sdwan_plugin
./palco_plugins/sdwan/sdwan_plugin/devices
./palco_plugins/sdwan/sdwan_plugin/protocols
./raikou
./raikou/components
./raikou/components/log-collector
./raikou/components/ssh
./raikou/testbed-ca
./test_suites
./test_suites/pytest_fw
./test_suites/pytest_fw/features
./test_suites/pytest_fw/step_defs
./test_suites/pytest_fw/unit
./test_suites/pytest_fw/unit/test_step_defs
./test_suites/robot_fw
./test_suites/system_use_cases
```

- [ ] **Step 4: Commit the verbatim copy**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/sdwan-digital-twin
git commit -m "examples/sdwan-digital-twin: copy from palco-bdd (verbatim, pre-rename)"
```

---

## Task 3: Rename `palco_*` directories to `vitro_*`

**Files:**
- Rename: `examples/sdwan-digital-twin/palco_config/` → `vitro_config/`
- Rename: `examples/sdwan-digital-twin/palco_plugins/` → `vitro_plugins/`

- [ ] **Step 1: Rename via `git mv`**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
git mv palco_config vitro_config
git mv palco_plugins vitro_plugins
```

- [ ] **Step 2: Verify**

```bash
ls -1
```
Expected (no `palco_*` entries):
```
README.md
docs
raikou
test_suites
vitro_config
vitro_plugins
```

- [ ] **Step 3: Commit**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add -A examples/sdwan-digital-twin
git commit -m "examples/sdwan-digital-twin: rename palco_config/palco_plugins -> vitro_config/vitro_plugins"
```

---

## Task 4: Rewrite plugin `pyproject.toml`

**Files:**
- Modify: `examples/sdwan-digital-twin/vitro_plugins/sdwan/pyproject.toml`

- [ ] **Step 1: Replace the manifest body**

Open `vitro_plugins/sdwan/pyproject.toml` and replace its `[project]` block. Final contents:

```toml
[project]
name = "vitro-sdwan"
version = "0.1.0"
description = "Vitro plugin for SD-WAN digital twin testing"
requires-python = ">=3.11"
dependencies = [
    "vitro",
    "testprotocols",
    "testoperations",
    "playwright",
    "httpx>=0.27",
]

[project.entry-points."vitro"]
sdwan = "sdwan_plugin"

[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.build_meta"
```

(`palco-linux-bases` removed; `palco` → `vitro`; entry-point group `palco` → `vitro`; package name `palco-sdwan` → `vitro-sdwan`.)

- [ ] **Step 2: Verify TOML parses**

Run:
```bash
python3.12 -c "import tomllib; tomllib.load(open('/home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin/vitro_plugins/sdwan/pyproject.toml','rb'))"
```
Expected: no output.

- [ ] **Step 3: Commit**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/sdwan-digital-twin/vitro_plugins/sdwan/pyproject.toml
git commit -m "examples/sdwan-digital-twin: rewrite plugin pyproject (vitro-sdwan, drop palco-linux-bases)"
```

---

## Task 5: Rewrite plugin Python imports and hook names

**Files:**
- Modify (all under `examples/sdwan-digital-twin/vitro_plugins/sdwan/sdwan_plugin/`):
  - `__init__.py`
  - `devices/__init__.py`
  - `devices/_connect.py`
  - `devices/_linux_iface.py`
  - `devices/sdwan_router.py`
  - `devices/traffic_generator.py`
  - `devices/traffic_controller.py`
  - `devices/qoe_client.py`
  - `devices/streaming_server.py`
  - `protocols/__init__.py`
  - `protocols/streaming.py`

- [ ] **Step 1: Apply the sed rename across the plugin tree**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
find vitro_plugins/sdwan -type f -name '*.py' -exec sed -i \
  -e 's|from palco import hookimpl|from vitro import hookimpl|g' \
  -e 's|from palco\.devices\.base_devices\.palco_device import PalcoDevice|from vitro.devices.base_devices.vitro_device import VitroDevice|g' \
  -e 's|from palco\.libraries\.palco_pexpect import PalcoPexpect|from vitro.libraries.vitro_pexpect import VitroPexpect|g' \
  -e 's|from palco\.libraries\.palco_config import PalcoConfig|from vitro.libraries.vitro_config import VitroConfig|g' \
  -e 's|from palco\.libraries\.device_manager import|from vitro.libraries.device_manager import|g' \
  -e 's|from palco\.libraries\.connection_factory import|from vitro.libraries.connection_factory import|g' \
  -e 's|from palco\.exceptions import|from vitro.exceptions import|g' \
  -e 's|from palco\.|from vitro.|g' \
  -e 's|\bPalcoDevice\b|VitroDevice|g' \
  -e 's|\bPalcoPexpect\b|VitroPexpect|g' \
  -e 's|\bPalcoConfig\b|VitroConfig|g' \
  -e 's|\bPalcoError\b|VitroError|g' \
  -e 's|\bpalco_device_boot\b|vitro_device_boot|g' \
  -e 's|\bpalco_device_configure\b|vitro_device_configure|g' \
  -e 's|\bpalco_add_devices\b|vitro_add_devices|g' \
  {} +
```

- [ ] **Step 2: Verify no `palco` references remain in plugin sources** (allow `testprotocols`/`testoperations` to pass through — they don't match)

```bash
grep -rn '\bpalco\b\|Palco\|PALCO\|palco_device_\|palco_add_devices\|palco_server_' vitro_plugins/sdwan/ | grep -v __pycache__
```
Expected: zero hits. If anything matches, inspect manually and fix.

- [ ] **Step 3: Compile-check Python syntax**

```bash
python3.12 -m compileall -q vitro_plugins/sdwan/sdwan_plugin/
echo "exit:$?"
```
Expected: `exit:0`. (Import resolution is not validated here; runtime install will cover that.)

- [ ] **Step 4: Commit**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/sdwan-digital-twin/vitro_plugins
git commit -m "examples/sdwan-digital-twin: rename palco -> vitro in plugin source (imports, classes, hook impls)"
```

---

## Task 6: Rewrite test infrastructure imports and fixture references

**Files:**
- Modify: `examples/sdwan-digital-twin/test_suites/pytest_fw/conftest.py`
- Modify: `examples/sdwan-digital-twin/test_suites/pytest_fw/unit/conftest.py`
- Modify: `examples/sdwan-digital-twin/test_suites/pytest_fw/step_defs/sdwan_steps.py`
- Modify: `examples/sdwan-digital-twin/test_suites/pytest_fw/unit/test_step_defs/test_sdwan_steps.py`
- Modify: `examples/sdwan-digital-twin/test_suites/pytest_fw/test_sdwan.py` (if it references the fixture)

- [ ] **Step 1: Apply the sed rename across test files**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
find test_suites -type f -name '*.py' -exec sed -i \
  -e 's|from pytest_palco\.palco_fixtures import |from pytest_vitro.vitro_fixtures import |g' \
  -e 's|\bpalco_config\b|vitro_config|g' \
  -e 's|from palco\.|from vitro.|g' \
  -e 's|\bPalcoDevice\b|VitroDevice|g' \
  -e 's|\bPalcoPexpect\b|VitroPexpect|g' \
  -e 's|\bPalcoConfig\b|VitroConfig|g' \
  {} +
```

- [ ] **Step 2: Verify the conftest imports**

```bash
grep -n 'pytest_vitro\|pytest_palco\|palco_fixtures\|vitro_fixtures\|palco_config\|vitro_config' test_suites/pytest_fw/conftest.py test_suites/pytest_fw/unit/conftest.py
```
Expected lines that look like:
```
test_suites/pytest_fw/conftest.py:N:from pytest_vitro.vitro_fixtures import (bf_context, device_manager, vitro_config)
test_suites/pytest_fw/conftest.py:M:__all__ = ["bf_context", "device_manager", "vitro_config"]
```
No `pytest_palco` or `palco_fixtures` or `palco_config` should appear.

- [ ] **Step 3: Verify nothing else in test_suites references palco**

```bash
grep -rn '\bpalco\b\|Palco\|PALCO\|pytest_palco' test_suites/ | grep -v __pycache__
```
Expected: zero hits.

- [ ] **Step 4: Compile-check Python syntax**

```bash
python3.12 -m compileall -q test_suites/
echo "exit:$?"
```
Expected: `exit:0`.

- [ ] **Step 5: Commit**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/sdwan-digital-twin/test_suites
git commit -m "examples/sdwan-digital-twin: rewrite test imports to pytest_vitro / vitro_fixtures"
```

---

## Task 7: Rewrite docker-compose project name

**Files:**
- Modify: `examples/sdwan-digital-twin/raikou/docker-compose-sdwan.yaml`

- [ ] **Step 1: Apply the rename**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
sed -i \
  -e 's|^name: palco-bdd-sdwan$|name: vitro-bdd-sdwan|' \
  -e 's|palco-bdd-sdwan|vitro-bdd-sdwan|g' \
  raikou/docker-compose-sdwan.yaml
```

- [ ] **Step 2: Verify**

```bash
grep -n 'palco-bdd-sdwan\|vitro-bdd-sdwan' raikou/docker-compose-sdwan.yaml
```
Expected: only `vitro-bdd-sdwan` lines. Zero `palco-bdd-sdwan` lines.

- [ ] **Step 3: Sanity-check the compose file parses**

```bash
docker compose -f raikou/docker-compose-sdwan.yaml config -q
echo "exit:$?"
```
Expected: `exit:0`.

- [ ] **Step 4: Commit**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/sdwan-digital-twin/raikou/docker-compose-sdwan.yaml
git commit -m "examples/sdwan-digital-twin: rename docker-compose project to vitro-bdd-sdwan"
```

---

## Task 8: Rewrite README and docs

**Files:**
- Modify: `examples/sdwan-digital-twin/README.md`
- Modify: `examples/sdwan-digital-twin/docs/must-fix.md`
- Modify: `examples/sdwan-digital-twin/docs/testbed-configuration.md`

- [ ] **Step 1: Apply blanket vitro renames in docs**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
for f in README.md docs/must-fix.md docs/testbed-configuration.md; do
  sed -i \
    -e 's|palco_config|vitro_config|g' \
    -e 's|palco_plugins|vitro_plugins|g' \
    -e 's|palco-bdd-sdwan|vitro-bdd-sdwan|g' \
    -e 's|palco-bdd|vitro-bdd|g' \
    -e 's|palco-sdwan|vitro-sdwan|g' \
    -e 's|pytest-palco|pytest-vitro|g' \
    -e 's|pytest_palco|pytest_vitro|g' \
    -e 's|palco_fixtures|vitro_fixtures|g' \
    -e 's|\bpalco\b|vitro|g' \
    -e 's|\bPalco\b|Vitro|g' \
    "$f"
done
```

- [ ] **Step 2: Replace the README Quick Start install block**

Open `examples/sdwan-digital-twin/README.md`. Locate the Quick Start install block (commands starting with `uv venv`). Replace it entirely with:

```bash
# 1. Create the venv
uv venv --python 3.12 --seed .venv-3.12
source .venv-3.12/bin/activate

# 2. Install vitro core (from PyPI), the test-side packages (local
#    editable), the SD-WAN plugin, and pytest-bdd.
uv pip install vitro
uv pip install -e /path/to/testprotocols/packages/testprotocols
uv pip install -e /path/to/testprotocols/packages/testoperations
uv pip install -e /path/to/pytest-palco   # branch: vitro (provides pytest-vitro)
uv pip install -e vitro_plugins/sdwan/
uv pip install "pytest-bdd>=8.1" pytest httpx playwright
.venv-3.12/bin/playwright install chromium

# 3. Generate the testbed CA (one-time)
(cd raikou/testbed-ca && ./generate-certs.sh)

# 4. Start the docker-compose testbed
docker compose -p vitro-bdd-sdwan -f raikou/docker-compose-sdwan.yaml up -d

# 5. Run BDD scenarios
pytest test_suites/pytest_fw/ \
    --board-name sdwan-digital-twin \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json
```

(Important: `pytest-palco @ vitro branch` is the placeholder that ships as the `pytest-vitro` PyPI name. When the official `pytest-vitro` lands, swap step 4 of the install block to `uv pip install pytest-vitro`.)

- [ ] **Step 3: Remove `LinuxDevice` mentions from `docs/*.md` only**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
grep -n 'LinuxDevice' docs/*.md
```

For each hit reported, open the file and either delete the sentence containing `LinuxDevice` (if it's purely architectural background that's now obsolete) or rewrite the surrounding paragraph in framework-neutral terms (e.g. "the substrate's native command execution"). The user's rule is "removed from the code but still needs to be removed from the documentation" — apply that strictly to `.md` files in `docs/` and `README.md` only.

After edits, re-run the grep and confirm zero hits.

- [ ] **Step 4: Verify no stray palco references remain in docs**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
grep -rn '\bpalco\b\|Palco\|palco-linux-bases\|palco-commons\|palco-templates\|palco-bases\|palco-operations' README.md docs/
```
Expected: zero hits. If the grep returns anything, the rename map missed it — patch by hand.

- [ ] **Step 5: Commit**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git add examples/sdwan-digital-twin/README.md examples/sdwan-digital-twin/docs
git commit -m "examples/sdwan-digital-twin: rewrite README and docs (vitro rename, LinuxDevice removed from docs)"
```

---

## Task 9: Final sweep for stray references

**Files:** verification only.

- [ ] **Step 1: Full-tree grep**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
grep -rn '\bpalco\b\|\bPalco\b\|PALCO_\|palco-linux-bases\|palco-commons\|pytest_palco\|palco_fixtures\|palco_config/\|palco_plugins/' \
  --include='*.py' \
  --include='*.toml' \
  --include='*.ini' \
  --include='*.yaml' \
  --include='*.yml' \
  --include='*.json' \
  --include='*.md' \
  --include='*.sh' \
  | grep -v __pycache__
```
Expected: **zero hits**. If anything matches, decide individually whether to rewrite (almost always yes) or whether it's an architectural reference that can stay (almost never).

- [ ] **Step 2: Verify the lifecycle hook names are correct**

```bash
grep -rn 'def palco_\|def vitro_' vitro_plugins/sdwan/sdwan_plugin/devices/*.py | head -20
```
Expected: zero `def palco_` matches; multiple `def vitro_device_boot` / `def vitro_device_configure` matches across the 5 device files.

- [ ] **Step 3: Verify entry-point group is `vitro`**

```bash
grep -n 'entry-points' vitro_plugins/sdwan/pyproject.toml
```
Expected line: `[project.entry-points."vitro"]`.

No commit — verification only. If Steps 1-3 surface issues, fix and amend the relevant prior task's commit (or add a small fixup commit).

---

## Task 10: Create the venv and install dependencies

**Files:**
- Create: `examples/sdwan-digital-twin/.venv-3.12/` (gitignored)

- [ ] **Step 1: Confirm `.venv-*` is gitignored**

```bash
grep -n '\.venv' /home/rjvisser/projects/req-tst/vitro-bdd/.gitignore
```
Expected: a `.venv*` or `.venv-*` line. If missing, add `.venv-*/` to `.gitignore` and commit as a fixup.

- [ ] **Step 2: Create the venv**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
uv venv --python 3.12 --seed .venv-3.12
.venv-3.12/bin/python --version
```
Expected: `Python 3.12.x`.

- [ ] **Step 3: Install dependencies**

```bash
SIBLINGS=/home/rjvisser/projects/req-tst
uv pip install --python .venv-3.12/bin/python \
  vitro \
  -e "$SIBLINGS/testprotocols/packages/testprotocols" \
  -e "$SIBLINGS/testprotocols/packages/testoperations" \
  -e "$SIBLINGS/pytest-palco" \
  -e vitro_plugins/sdwan \
  "pytest-bdd>=8.1" pytest httpx playwright
```

Expected: each line ends in `Installed N packages in …` and the final summary lists `vitro`, `testprotocols`, `testoperations`, `pytest-vitro`, `vitro-sdwan`, `pytest-bdd`, plus transitive deps. No `palco`-named packages should appear in the install list (the `pytest-palco` directory ships as the `pytest-vitro` package on its `vitro` branch).

- [ ] **Step 4: Install Playwright Chromium**

```bash
.venv-3.12/bin/playwright install chromium 2>&1 | tail -5
```
Expected: success message ("Chromium ... downloaded to ..." or "is already downloaded").

- [ ] **Step 5: Sanity-import critical packages**

```bash
.venv-3.12/bin/python -c "
import vitro
import pytest_vitro
import pytest_vitro.vitro_fixtures
import testprotocols.devices.sdwan
import testoperations
import sdwan_plugin
from importlib.metadata import entry_points
plugins = [ep.name for ep in entry_points(group='vitro')]
assert 'sdwan' in plugins, f'sdwan not registered: {plugins}'
print('imports ok; vitro plugins:', plugins)
"
```
Expected: `imports ok; vitro plugins: [..., 'sdwan', ...]`. If `sdwan` isn't in the list, the plugin's `pyproject.toml` entry-point group is wrong — go back to Task 4 and verify.

No commit — venv is gitignored. Just a snapshot for sanity.

---

## Task 11: Generate the testbed CA

**Files:**
- Create: `examples/sdwan-digital-twin/raikou/testbed-ca/pki/*` (gitignored)

- [ ] **Step 1: Run the generator**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin/raikou/testbed-ca
./generate-certs.sh 2>&1 | tail -5
```
Expected: cert files appear in `pki/`.

- [ ] **Step 2: Verify CA artifacts**

```bash
ls pki/ca.crt pki/private/ca.key
```
Expected: both files exist.

No commit — CA artifacts are gitignored.

---

## Task 12: Run unit tests (no docker required)

**Files:**
- Run: `examples/sdwan-digital-twin/test_suites/pytest_fw/unit/`

- [ ] **Step 1: Execute the unit tests**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
.venv-3.12/bin/pytest test_suites/pytest_fw/unit/ -v 2>&1 | tee /tmp/sdwan-unit.log | tail -30
```
Expected: all tests `PASSED`. If anything fails, the most likely cause is a missed `palco_config` → `vitro_config` rename in `unit/test_step_defs/test_sdwan_steps.py` — fix and re-run.

- [ ] **Step 2: Diagnose any failures**

If failures involve missing fixtures, run `grep -n 'palco' test_suites/pytest_fw/unit/test_step_defs/test_sdwan_steps.py` and fix any remaining references. Re-run Step 1.

- [ ] **Step 3: Commit any fixes from this task**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git status
git add -p examples/sdwan-digital-twin
git commit -m "examples/sdwan-digital-twin: fixes from unit-test run"  # only if there are changes
```

(If no changes, skip the commit.)

---

## Task 13: Bring up the testbed and run BDD scenarios

**Files:**
- Run: `examples/sdwan-digital-twin/test_suites/pytest_fw/`

- [ ] **Step 1: Bring up docker-compose**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
docker compose -p vitro-bdd-sdwan -f raikou/docker-compose-sdwan.yaml up -d
```
Expected: docker pulls images and starts containers. Re-run if you hit transient pull failures.

- [ ] **Step 2: Wait for services and verify**

```bash
sleep 30
docker compose -p vitro-bdd-sdwan ps
```
Expected: all services in `Up` (or `Up (healthy)`). If any are `Restarting` or `Exit N`, capture `docker compose -p vitro-bdd-sdwan logs <service> --tail=100` and stop to diagnose.

- [ ] **Step 3: Run the BDD scenarios**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd/examples/sdwan-digital-twin
.venv-3.12/bin/pytest test_suites/pytest_fw/ \
    --board-name sdwan-digital-twin \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    -v 2>&1 | tee /tmp/sdwan-pytest.log | tail -40
```
Expected: 3 feature files collected, ~9 scenarios run, all `PASSED`. Failures are most likely from:
- Plugin not discovered: re-check Task 4 entry-point group and re-run `.venv-3.12/bin/uv pip install -e vitro_plugins/sdwan --reinstall`.
- Import error referencing `palco.*`: re-run Task 9 grep and fix.
- Docker service still warming up: re-run pytest after another `sleep 30`.

- [ ] **Step 4: Tear down**

```bash
docker compose -p vitro-bdd-sdwan down -v
```

- [ ] **Step 5: Commit any test-driven fixes**

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd
git status
git add -p examples/sdwan-digital-twin
git commit -m "examples/sdwan-digital-twin: fixes from BDD scenario run"  # only if there are changes
```

(If no changes, skip the commit.)

---

## Task 14: Push

**Files:** none modified.

- [ ] **Step 1: Push**

The user must run this — the auto-permission classifier blocks direct pushes to `main` from the assistant.

```bash
cd /home/rjvisser/projects/req-tst/vitro-bdd && git push
```

---

## Acceptance Criteria

- `examples/sdwan-digital-twin/` lives in vitro-bdd with `vitro_config/`, `vitro_plugins/`, and renamed plugin manifest.
- Zero `palco` / `Palco` / `palco-commons` / `palco-linux-bases` / `pytest_palco` references in the example tree (verified by grep in Task 9).
- All `def palco_device_*` are now `def vitro_device_*` (5 device files).
- Plugin pyproject is `name = "vitro-sdwan"`, entry-point group `vitro`, dependencies `vitro + testprotocols + testoperations + playwright + httpx`.
- `docs/*.md` and `README.md` contain zero `LinuxDevice` mentions.
- `.venv-3.12/` exists; `vitro`, `pytest-vitro`, `testprotocols`, `testoperations`, `vitro-sdwan`, `pytest-bdd`, `playwright` all installed.
- Plugin's `sdwan` entry-point is discovered (Task 10 Step 5 passes).
- Unit tests pass (Task 12).
- BDD scenarios pass against the docker-compose testbed (Task 13).
- Commits pushed to `origin/main`.

---

## Risks / Gotchas

1. **`pytest-palco` must be on the `vitro` branch.** If a contributor checks out `main` to look at something and forgets to switch back, the install in Task 10 will silently install the palco-flavoured package and tests will fail at import time with `ModuleNotFoundError: pytest_vitro`. Task 1 Step 1 catches this; re-verify if test imports break.

2. **`palco-linux-bases` is OBSOLETE.** Do NOT add it back. If you see code that wants `LinuxDevice` or `linux_iface` shape, the substitute lives in `vitro.libraries.vitro_pexpect.VitroPexpect` (used as the base for `_connect.py` and `_linux_iface.py`).

3. **`testprotocols` and `testoperations` are not on PyPI.** They must be installed editably from local paths. When/if they get published, the install block in the README's Quick Start can be simplified.

4. **`palco_config` fixture name is rebranded to `vitro_config` by pytest-vitro.** Step defs / conftest / unit tests must all reference `vitro_config`. The rename map's `\bpalco_config\b` substitution handles this, but watch for any `palco_config` strings that snuck into JSON paths or messages — those `palco_config/` directory references are caught by the `palco_config/` part of the rename map.

5. **Playwright Chromium must be installed.** The QoE client uses Chromium via `playwright.sync_api`. Skipping Task 10 Step 4 will surface as "Executable doesn't exist" on the first QoE scenario.

6. **Docker compose project name.** The README, compose file, and any docs that quote `docker compose -p ...` all reference `vitro-bdd-sdwan`. Cross-check after edits.

7. **Auto-permission classifier blocks `git push main`.** The user runs the push themselves (Task 14).

8. **Legacy fixture name `bf_context` stays.** Don't rename it to `vitro_context` — pytest-vitro preserved the boardfarm-era name to minimise churn in test code that consumes it.
