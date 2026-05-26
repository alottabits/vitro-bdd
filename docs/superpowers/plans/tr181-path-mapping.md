# Tr069Firewall → TR-181 path mapping

**Status: DEFERRED — UCI-only scope (see plan Scope addendum, 2026-05-18).**

This document is the canonical mapping from the abstract `Firewall` Protocol methods to TR-181 paths that an ACS-driven CPE driver would issue over CWMP. It is intentionally **empty** in the current scope: the Phase 0 capability probe (`prplos-tr069-capability-probe.md`) confirmed that this prplOS build does not expose any of `Device.Firewall.*`, `Device.NAT.PortMapping.*`, or `Device.X_PRPL_Firewall.*` — every Tr069Firewall method would therefore have nothing to map to, and the entire `Tr069Firewall` impl (Phase 4 of the plan) is deferred.

## When to re-populate this document

Re-populate after both of:

1. The prplOS image on the RPi has been rebuilt (or otherwise modified) to include the `tr181-firewall`, `tr181-nat`, and any required `tr181-ip-*` ambiorix data-model packages.
2. Phase 0's Task 3 probe has been re-run against the updated image and a non-empty set of `Device.Firewall.*` / `Device.NAT.PortMapping.*` paths is now exposed.

When that happens, fill in the table below from the new probe output, then re-enable Phase 4 of the plan (Tasks 21–23) and UC-CPE-FW-04 (Task 30) in a follow-up plan revision.

## Mapping table (empty placeholder)

| `Firewall` method | TR-181 path | Notes |
|---|---|---|
| `add_rule(chain, FirewallRule)` | _(populate after re-probe)_ | |
| `list_rules(chain)` | _(populate after re-probe)_ | |
| `get_rule(chain, name)` | _(populate after re-probe)_ | |
| `remove_rule(chain, name)` | _(populate after re-probe)_ | |
| `flush_chain(chain)` | _(populate after re-probe)_ | |
| `set_default_policy(chain, policy)` | _(populate after re-probe)_ | |
| `get_default_policy(chain)` | _(populate after re-probe)_ | |
| `add_port_mapping(PortMapping)` | _(populate after re-probe)_ | |
| `list_port_mappings()` | _(populate after re-probe)_ | |
| `remove_port_mapping(name)` | _(populate after re-probe)_ | |
| `set_port_mapping_enabled(name, bool)` | _(populate after re-probe)_ | |

## What works without TR-181 firewall data model

Per the probe, `Device.ManagementServer.*` is fully exposed and the CWMP daemon implements the standard RPCs (Inform, GetParameterValues, SetParameterValues, AddObject, DeleteObject, Reboot, FactoryReset, Download, ScheduleInform). UC-CPE-FW-05's reboot leg uses `Reboot` and is unaffected by this scope decision.
