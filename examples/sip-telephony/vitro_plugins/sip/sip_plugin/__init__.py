"""Palco plugin for SIP telephony testing.

Registers SIP device types with Palco's plugin system via hookimpl.
Lifecycle hooks (palco_device_boot, palco_device_configure) are defined
on the device classes themselves, following the boardfarm convention.
"""

from palco import hookimpl

from sip_plugin.devices.kamailio_sip_server import KamailioSipServer
from sip_plugin.devices.pjsua_phone import PjsuaPhone


@hookimpl
def palco_add_devices():
    """Register SIP device types with Palco."""
    return {
        "linux_sip_phone": PjsuaPhone,
        "linux_sip_server": KamailioSipServer,
    }
