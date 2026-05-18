"""Vitro plugin for the cpe-gateway example — physical RPi prplOS CPE driven over serial console.

Per the plan's console-only scope addendum (2026-05-18), the ACS + Mongo
containers in the testbed exist for boot-time TR-069 provisioning realism
only; no vitro device driver is registered for them.
"""

from vitro import hookimpl

from cpe_plugin.devices.genieacs_acs import GenieacsAcs
from cpe_plugin.devices.linux_substrate import LanClient, WanServer
from cpe_plugin.devices.rpi_prplos_cpe import RpiPrplosCpe


@hookimpl
def vitro_add_devices():
    """Register device types with Vitro."""
    return {
        "linux_acs":        GenieacsAcs,
        "linux_cpe":        RpiPrplosCpe,
        "linux_wan_server": WanServer,
        "linux_lan_client": LanClient,
    }
