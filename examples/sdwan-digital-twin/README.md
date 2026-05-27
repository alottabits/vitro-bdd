# SD-WAN Digital Twin (Vitro Example)

Automated testing of SD-WAN / WAN Edge appliances using a fully containerized
"digital twin" testbed. A Linux Router with FRR + StrongSwan acts as the DUT.

## Quick Start

```bash
# 1. Create a self-contained virtual environment
uv venv --python 3.12 --seed .venv-3.12
source .venv-3.12/bin/activate

# 2. Install vitro core (from PyPI), the test-side packages (local
#    editable), the SD-WAN plugin, and pytest-bdd.
uv pip install vitro
uv pip install -e /path/to/testprotocols/packages/testprotocols
uv pip install -e /path/to/testprotocols/packages/testoperations
uv pip install -e /path/to/pytest-palco   # branch: vitro (provides pytest-vitro)
uv pip install -e vitro_plugins/sdwan/
uv pip install "pytest-bdd>=8.1" pytest pytest-html httpx playwright
.venv-3.12/bin/playwright install chromium

# 3. Generate the testbed CA (one-time)
(cd raikou/testbed-ca && ./generate-certs.sh)

# 4. Start the docker-compose testbed
docker compose -p vitro-bdd-sdwan -f raikou/docker-compose-sdwan.yaml up -d

# 5. Run BDD scenarios (HTML report written under reports/)
pytest test_suites/pytest_fw/ \
    --board-name sdwan-digital-twin \
    --inventory-config vitro_config/inventory.json \
    --env-config vitro_config/environment.json \
    --html=reports/pytest-bdd.html --self-contained-html
```

The HTML report uses [`pytest-html`](https://pytest-html.readthedocs.io/);
`--self-contained-html` inlines CSS/JS so the report is a single file you
can attach to a bug report or CI artifact. Each scenario's "Captured log
call" section in the report shows a per-step Gherkin trace
(`Given/When/Then ... PASS|FAIL`) emitted by `pytest_bdd_*_step` hooks in
`conftest.py`; set `BDD_VERBOSE_FIXTURES=1` to also surface pytest-bdd's
fixture-provider DEBUG logging when troubleshooting step resolution. The
`reports/` directory is gitignored.

## Five-Layer Architecture

| Layer | Location |
|-------|----------|
| L0 — System Use Cases | `test_suites/system_use_cases/` |
| L1 — Gherkin Features | `test_suites/pytest_fw/features/` |
| L2 — Step Definitions | `test_suites/pytest_fw/step_defs/` |
| L3 — Operations | `vitro_plugins/sdwan/sdwan_plugin/operations/` |
| L4 — Templates + Devices | `vitro_plugins/sdwan/sdwan_plugin/templates/` and `devices/` |

## Use Cases

| Use Case | Feature File |
|----------|-------------|
| UC-SDWAN-01 WAN Failover | WAN Failover Maintains Application Continuity.feature |
| UC-SDWAN-02 Remote Worker Access | Remote Worker Accesses Cloud Application.feature |
| UC-SDWAN-06 QoS Priority | QoS Priority Under WAN Contention.feature |

## Testbed

13 containerized services orchestrated via Raikou OVS. See `raikou/docker-compose-sdwan.yaml`.
