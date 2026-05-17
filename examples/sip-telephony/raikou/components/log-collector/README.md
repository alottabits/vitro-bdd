# Log Collector — Centralized Logging for Boardfarm Testbed

Fluent Bit-based centralized log collector. Provides a unified, chronologically ordered timeline of events across all testbed containers.

## Design

- **Management network only** — Not in Raikou `config_sip.json`. Receives no OVS interfaces. Sits exclusively on the Docker management network (192.168.55.0/24).
- **Non-invasive** — Containers write to stdout/stderr as usual; Docker captures; Fluent Bit tails.
- **Works with `network_mode: none`** — Docker captures DUT (sipcenter) stdout/stderr regardless of network configuration.

## Configuration

| File | Purpose |
|------|---------|
| `fluent-bit.conf` | Main config: tail Docker logs, enrich with testbed label, write unified output |
| `parsers.conf` | Docker JSON log format parser |

## Output

- **Path:** `raikou/logs/sip-testbed.log` (mounted from host)
- **Format:** `[timestamp] [container_name] message` (one line per log entry)
- **Board name:** for example `sip-testbed` (matches `pytest --board-name sip-testbed`)

## Usage

```bash
# Live tail — all containers
tail -f raikou/logs/sip-testbed.log

# Filter by container
grep "sipcenter" raikou/logs/sip-testbed.log | tail -50

# Correlate by time window
awk '/2026-02-26T10:23:40/,/2026-02-26T10:23:46/' raikou/logs/sip-testbed.log
```

## Retention

Host-side `logrotate` keeps 7 days of rotated logs. Fluent Bit has no rotation of its own; rotation is handled by the system `logrotate.timer` (nightly) using `copytruncate`, so Fluent Bit keeps its open file descriptor and resumes writing without a restart.

Install on a new host:

```bash
sudo tee /etc/logrotate.d/sip-testbed > /dev/null <<'EOF'
/path/to/vitro-bdd/examples/sip-telephony/raikou/logs/sip-testbed.log {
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

Rotated files land next to the live log as `sip-testbed.log-YYYYMMDD.gz` (most recent rotation stays uncompressed for one cycle due to `delaycompress`). Force an immediate rotation with `sudo logrotate -v -f /etc/logrotate.d/sip-testbed`.

## References

- `docs/Centralized_Log_Collector_Implementation.md`
- `docs/SDWAN_Testbed_Configuration.md §5.4`
