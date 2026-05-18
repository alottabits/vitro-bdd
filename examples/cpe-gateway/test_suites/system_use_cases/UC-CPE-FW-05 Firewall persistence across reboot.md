# UC-CPE-FW-05 — Firewall rules persist across reboot

| Field | Value |
|---|---|
| **Use case ID** | UC-CPE-FW-05 |
| **Primary actor** | Operator |
| **Scope** | Single CPE under test |
| **Level** | User goal |
| **Status** | Implemented (reboot via serial console; TR-069 reboot path deferred per scope addendum 2026-05-18) |

## Goal

Verify that operator-added firewall configuration survives a CPE reboot. Subscribers and operators depend on the gateway's policy being durable: a power blip, a remote restart, or a scheduled maintenance window should not silently revert exposed services to default-closed.

## Stakeholders & interests

- **Operator** — wants confidence that yesterday's port-forward configuration is still in effect after this morning's reboot, without re-applying it.
- **Subscriber** — wants exposed services (e.g. NAS, doorbell, game server) to keep working through restarts.
- **Auditor** — wants the firewall to be persistent state, not ephemeral, so audit trails matter.

## Preconditions

- The CPE is in its factory-default firewall state.
- A LAN host runs an HTTP service on port 80.
- The CPE's CWMP daemon is functional and informs the ACS (the test session uses the ACS-side Boot Inform as the "fully back up" signal; see UC-CPE-FW-01 baseline + the boot hook in `RpiPrplosCpe.vitro_device_boot`).

## Trigger

Operator adds a port forward, then the CPE reboots (planned maintenance, power cycle, or operator-initiated `reboot`).

## Main success scenario

1. The operator adds a port forward "lan_http" mapping WAN port 80 to the LAN host.
2. A WAN client confirms the LAN service is reachable via the CPE's WAN IP.
3. The operator reboots the CPE via the serial console (`reboot`).
4. The CPE returns to service within the recovery SLO (currently 120 seconds — defensible upper bound for a fresh prplOS boot on RPi 4; empirical baseline runs land at ~30–60s).
5. The "lan_http" rule is still present in `uci show firewall` after the reboot.
6. A WAN client can still reach the LAN service via the CPE's WAN IP.

## Success guarantees

- The rule survives the reboot — `uci show firewall` post-reboot lists the same `redirect` section.
- The data-plane behaviour matches: the WAN→LAN HTTP probe succeeds the same way it did before the reboot.
- Recovery completes within the SLO.

## Failure extensions

- **4a.** CPE does not return to service within 120s → either prplOS boot is genuinely too slow (image regression; investigate `/var/log/messages` after a manual recovery) or DHCP / iCWMPD / network is broken (no Boot Inform reaches the ACS). The boot hook's `_wait_for_post_reboot_inform` will raise TimeoutError; that's the failure signal.
- **5a.** Rule missing after reboot → operator probably forgot `uci commit firewall` before rebooting (UCI changes without commit live in `/tmp/.uci/` and don't persist). Confirm the UciFirewall impl always commits before returning.
- **6a.** Rule is present but the data-plane probe fails → `fw4 reload` ran during boot but didn't activate the redirect; check `fw4 print` post-boot for whether the rule made it into the running ruleset.

## Out of scope

- Reboot via TR-069 Reboot RPC — deferred for now (the example uses console reboot for consistency with the UCI-only scope and to avoid the dependency on a working ACS-to-CPE connection-request path, which the prplOS image on this RPi doesn't expose; see `prplos-tr069-capability-probe.md`).
- Factory-reset persistence (reset to defaults should NOT preserve rules) — separate UC for v2.

## Traceability

| Layer | Artifact |
|---|---|
| L1 — Feature | `test_suites/pytest_fw/features/UC-CPE-FW-05 Firewall persistence across reboot.feature` |
| L2 — Step defs | `test_suites/pytest_fw/step_defs/reboot_steps.py` (Phase 8 Task 37) + `firewall_steps.py` for the add/observe steps |
| L3 — Operations | n/a in this scope (the reboot is a direct `cpe.execute_command("reboot")` plus a wait for the boot hook's success signal) |
| L4 — Protocols | `testprotocols.firewall.Firewall.add_port_mapping/list_port_mappings` |
| Driver | `cpe_plugin.devices.rpi_prplos_cpe.RpiPrplosCpe` (the same reboot+wait logic as the boot hook) |
