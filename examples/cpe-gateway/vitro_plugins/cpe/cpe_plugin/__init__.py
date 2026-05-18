"""Vitro plugin for the cpe-gateway example — physical RPi prplOS CPE driven over serial console.

Per the plan's console-only scope addendum (2026-05-18), the ACS + Mongo
containers in the testbed exist for boot-time TR-069 provisioning realism
only; no vitro device driver is registered for them.
"""

from vitro import hookimpl


@hookimpl
def vitro_add_devices():
    """Register device types with Vitro.

    Returns an empty dict at the scaffold stage; RpiPrplosCpe is added in
    Phase 3 Task 15, supporting Linux container drivers (router/wan/lan/
    provisioner) in Task 25.
    """
    return {}
