# SIP Telephony (Palco Example)

Automated testing of SIP call flows using a containerized testbed: Kamailio
(dialog tracking, presence + MWI via pua_rpc, offline SIP MESSAGE via msilo,
JSONRPC admin channel) + RTPEngine as the SIP proxy, Asterisk `app_voicemail`
as the voicemail sidecar, and three pjsua phones — all on a single isolated
sip-segment OVS bridge.

Ported from boardfarm-bdd UC-12348 and extended with voicemail / MWI / hold
scenarios on the back of the `sip:v1.3.0` + `voicemail:v1.0.1` capability
upgrade (see `palco-bdd/docs/superpowers/specs/2026-04-22-sip-telephony-capability-upgrade-design.md`).

## Quick Start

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

# 3. Start the testbed
docker compose -p palco-bdd-sip -f raikou/docker-compose-sip.yaml up -d

# 4. Run tests
pytest test_suites/pytest_fw/ \
    --board-name sip-telephony \
    --inventory-config palco_config/inventory.json \
    --env-config palco_config/environment.json
```

## Five-Layer Architecture

| Layer | Location |
|-------|----------|
| L0 — System Use Cases | `test_suites/system_use_cases/` |
| L1 — Gherkin Features | `test_suites/pytest_fw/features/` |
| L2 — Step Definitions | `test_suites/pytest_fw/step_defs/` |
| L3 — Operations       | `palco-commons: packages/palco-operations/src/palco_operations/sip_phone.py` |
| L4 — Templates + Devices | `palco-commons: packages/palco-templates/src/palco_templates/{sip_server,sip_phone}.py` + this example's `palco_plugins/sip/sip_plugin/devices/{kamailio_sip_server,pjsua_phone}.py` |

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
  `sipcenter.palco.com` aliases. JSONRPC on Unix socket + HTTP on
  `172.25.1.5:8080` (sip-segment subnet ACL). `/var/log/kamailio/kamailio.log`
  is the authoritative log channel; `kamcmd dlg.stats_active` is the
  authoritative dialog count.
- `voicemail` (`ghcr.io/alottabits/test-components/voicemail:v1.0.1`) — Asterisk
  `app_voicemail` on `172.25.1.6`. Registers with sipcenter as
  `voicemail@sipcenter.palco.com`. Publishes MWI via `pua.publish` JSONRPC.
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
