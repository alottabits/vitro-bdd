"""Vitro plugin for SIP telephony testing.

Registers SIP device types with Vitro's plugin system via hookimpl.
Lifecycle hooks (vitro_device_boot, vitro_device_configure) are defined
on the device classes themselves, following the boardfarm convention.
"""

from vitro import hookimpl

from sip_plugin.devices.kamailio_sip_server import KamailioSipServer
from sip_plugin.devices.pjsua_phone import PjsuaPhone


@hookimpl
def vitro_add_devices():
    """Register SIP device types with Vitro."""
    return {
        "linux_sip_phone": PjsuaPhone,
        "linux_sip_server": KamailioSipServer,
    }
