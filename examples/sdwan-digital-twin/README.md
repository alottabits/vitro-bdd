# SD-WAN Digital Twin (Palco Example)

Automated testing of SD-WAN / WAN Edge appliances using a fully containerized
"digital twin" testbed. A Linux Router with FRR + StrongSwan acts as the DUT.

Ported from boardfarm-bdd to demonstrate palco as a standalone test framework.

## Quick Start

```bash
# 1. Create a self-contained virtual environment
uv venv --python 3.12 --seed .venv-3.12
source .venv-3.12/bin/activate

# 2. Install palco, pytest-palco, and the SDWAN plugin
#    Adjust paths to your local palco and pytest-palco repos
uv pip install -e /path/to/palco
uv pip install -e /path/to/pytest-palco
uv pip install -e palco_plugins/sdwan/
uv pip install pytest-bdd

# 3. Generate testbed CA certificates (one-time)
(cd raikou/testbed-ca && ./generate-certs.sh)

# 4. Start the testbed
docker compose -f raikou/docker-compose-sdwan.yaml up -d

# 5. Run tests
pytest test_suites/pytest_fw/ \
    --board-name sdwan-digital-twin \
    --inventory-config palco_config/inventory.json \
    --env-config palco_config/environment.json
```

## Five-Layer Architecture

| Layer | Location |
|-------|----------|
| L0 — System Use Cases | `test_suites/system_use_cases/` |
| L1 — Gherkin Features | `test_suites/pytest_fw/features/` |
| L2 — Step Definitions | `test_suites/pytest_fw/step_defs/` |
| L3 — Operations | `palco_plugins/sdwan/sdwan_plugin/operations/` |
| L4 — Templates + Devices | `palco_plugins/sdwan/sdwan_plugin/templates/` and `devices/` |

## Use Cases

| Use Case | Feature File |
|----------|-------------|
| UC-SDWAN-01 WAN Failover | WAN Failover Maintains Application Continuity.feature |
| UC-SDWAN-02 Remote Worker Access | Remote Worker Accesses Cloud Application.feature |
| UC-SDWAN-06 QoS Priority | QoS Priority Under WAN Contention.feature |

## Testbed

13 containerized services orchestrated via Raikou OVS. See `raikou/docker-compose-sdwan.yaml`.
