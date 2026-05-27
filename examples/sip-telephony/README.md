# SIP Telephony (Vitro Example)

Automated testing of SIP call flows using a containerized testbed: Kamailio
(dialog tracking, presence + MWI via pua_rpc, offline SIP MESSAGE via msilo,
JSONRPC admin channel) + RTPEngine as the SIP proxy, Asterisk `app_voicemail`
as the voicemail sidecar, and three pjsua phones — all on a single isolated
sip-segment OVS bridge.

## Quick Start

```bash
# 1. Create the venv
uv venv --python 3.12 --seed .venv-3.12
source .venv-3.12/bin/activate

# 2. Install vitro core (from PyPI), the test-side packages (local
#    editable), the SIP plugin, and pytest-bdd.
uv pip install vitro
uv pip install -e /path/to/testprotocols/packages/testprotocols
uv pip install -e /path/to/testprotocols/packages/testoperations
uv pip install -e /path/to/pytest-palco   # branch: vitro (provides pytest-vitro)
uv pip install -e vitro_plugins/sip/
uv pip install "pytest-bdd>=8.1" pytest pytest-html pexpect requests

# 3. Start the testbed
docker compose -p vitro-bdd-sip -f raikou/docker-compose-sip.yaml up -d

# 4. Run tests (HTML report written under reports/)
pytest test_suites/pytest_fw/ \
    --board-name sip-telephony \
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
| L3 — Operations       | `testoperations.sip_phone` |
| L4 — Protocols + Devices | `testprotocols.devices.voice.{SipServerDevice, SipPhoneDevice}` + this example's `vitro_plugins/sip/sip_plugin/devices/{kamailio_sip_server,pjsua_phone}.py` |

## Use Cases

| Use Case | Feature File |
|----------|-------------|
| UC-SIP-01 User Makes a One-Way Call | `UC-SIP-01 User Makes a One-Way Call.feature` |
| UC-SIP-02 Call Hold and Resume | `UC-SIP-02 Call Hold and Resume.feature` |
| UC-SIP-03 Voicemail Deposit and MWI | `UC-SIP-03 Voicemail Deposit and MWI.feature` |

## Testbed

5 device containers orchestrated via Raikou OVS on a single `sip-segment`
bridge, plus one observability sidecar on Docker's management network:

- `sipcenter` (`ghcr.io/alottabits/test-components/sip:v1.3.0`) — Kamailio +
  RTPEngine on `172.25.1.5`. Serves both `sipcenter.boardfarm.com` and
  `sipcenter.vitro.com` aliases. JSONRPC on Unix socket + HTTP on
  `172.25.1.5:8080` (sip-segment subnet ACL). `/var/log/kamailio/kamailio.log`
  is the authoritative log channel; `kamcmd dlg.stats_active` is the
  authoritative dialog count.
- `voicemail` (`ghcr.io/alottabits/test-components/voicemail:v1.0.1`) — Asterisk
  `app_voicemail` on `172.25.1.6`. Registers with sipcenter as
  `voicemail@sipcenter.vitro.com`. Publishes MWI via `pua.publish` JSONRPC.
- `phone1`: pjsua #1000 (`172.25.1.10`)
- `phone2`: pjsua #2000 (`172.25.1.11`)
- `phone3`: pjsua #3000 (`172.25.1.12`)
- `log-collector`: Fluent Bit, tails all container logs into a unified
  chronological file at `raikou/logs/sip-testbed.log` — invaluable when a
  scenario fails and you need the interleaved Kamailio + voicemail + phones
  view. See `raikou/components/log-collector/README.md`.

A CPE/NAT device is deliberately omitted. The six UC-SIP-01 main-path
scenarios exercise the SIP proxy's routing across every caller/callee
permutation of the three phones; UC-SIP-02 and UC-SIP-03 exercise the new
voicemail / MWI / hold capabilities. A future "sip-with-cpe" example will
reintroduce LAN/WAN segmentation when a NAT-traversal use case needs it. See
`raikou/docker-compose-sip.yaml`.

## DNS (sip-dns, since 2026-04-23)

The testbed runs `sip-dns:v1.0.0` at `172.25.1.2` on the sip-segment. It answers authoritative forward (A/AAAA) and reverse (IPv4 PTR) queries for every container in `config_sip.json`. All SIP consumers (`sipcenter`, `voicemail`, `phone1…3`) are launched with `DNS_IPv4=172.25.1.2`; images that support the knob (`sip:v1.3.0`, `voicemail:v1.0.2`) switch their resolv.conf to point at it.

The zone file is generated from `config_sip.json` by `./raikou/render-zone.sh config_sip.json raikou/zone/sip-segment.conf` and committed to git. Re-run the renderer after editing `config_sip.json`.

Verification commands:

    docker exec sipcenter dig +short @172.25.1.2 voicemail A    # → 172.25.1.6
    docker exec sipcenter dig +short @172.25.1.2 -x 172.25.1.6  # → voicemail.
    docker exec voicemail ping -c 1 sipcenter                   # → 1 received
