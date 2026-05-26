# Log Collector — Centralized Logging for cpe-gateway Testbed

Fluent Bit-based centralized log collector. Provides a unified, chronologically ordered timeline of events across all testbed containers (router, wan, lan, dhcp, acs, mongo). The RPi prplOS CPE under test is not containerised and therefore not captured here — its serial console output is captured separately by the CPE driver's `save_console_logs` path.

## Design

- **Management network only** — Not in Raikou `config_cpe.json`. Receives no OVS interfaces. Sits exclusively on the Docker management network.
- **Non-invasive** — Containers write to stdout/stderr as usual; Docker captures; Fluent Bit tails.
- **Works with `network_mode: none`** — Docker captures DUT stdout/stderr regardless of network configuration.

## Configuration

| File | Purpose |
|------|---------|
| `fluent-bit.conf` | Main config: tail Docker logs, enrich with testbed label, write unified output |
| `parsers.conf`    | Docker JSON log format parser |
| `format.lua`      | Lua filter — extracts container name from `config.v2.json`, formats as `[timestamp] [container] message` |

## Output

- **Path:** `raikou/logs/cpe-testbed.log` (mounted from host)
- **Format:** `[timestamp] [container_name] message` (one line per log entry)
- **Testbed label:** `cpe-testbed`

## Usage

```bash
# Live tail — all containers
tail -f raikou/logs/cpe-testbed.log

# Filter by container
grep "acs" raikou/logs/cpe-testbed.log | tail -50

# Correlate by time window
awk '/2026-05-19T10:23:40/,/2026-05-19T10:23:46/' raikou/logs/cpe-testbed.log
```

## Retention

Host-side `logrotate` keeps 7 days of rotated logs. Fluent Bit has no rotation of its own; rotation is handled by the system `logrotate.timer` (nightly) using `copytruncate`, so Fluent Bit keeps its open file descriptor and resumes writing without a restart.

Install on a new host:

```bash
sudo tee /etc/logrotate.d/cpe-testbed > /dev/null <<'EOF'
/path/to/vitro-bdd/examples/cpe-gateway/raikou/logs/cpe-testbed.log {
    daily
    rotate 7
    copytruncate
    missingok
    notifempty
    compress
    delaycompress
    dateext
}
EOF
```

Rotated files land next to the live log as `cpe-testbed.log-YYYYMMDD.gz` (most recent rotation stays uncompressed for one cycle due to `delaycompress`). Force an immediate rotation with `sudo logrotate -v -f /etc/logrotate.d/cpe-testbed`.

## Note on the RPi CPE

The RPi prplOS CPE under test runs outside Docker (attached via USB serial console + USB-Ethernet dongles). Its logs are **not** captured by this collector. The CPE driver (`cpe_plugin.devices.rpi_prplos_cpe.RpiPrplosCpe`) optionally records console traffic when `--save-console-logs <dir>` is passed to pytest; correlate by wall-clock timestamp against `cpe-testbed.log` when triaging cross-component issues.

## References

- Sibling examples: `examples/sip-telephony/raikou/components/log-collector/`, `examples/sdwan-digital-twin/raikou/components/log-collector/`
