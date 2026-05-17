"""Vitro plugin for SD-WAN digital twin testing.

Registers SD-WAN device types with Vitro's plugin system via hookimpl.
Lifecycle hooks (vitro_device_boot, vitro_device_configure) are defined
on the device classes themselves, following the boardfarm convention.
"""

from vitro import hookimpl

# Import plugin-local protocols module for its device_type() side-effect
# registrations (currently: StreamingServerDevice for linux_streaming_server).
import sdwan_plugin.protocols  # noqa: F401  - import-for-side-effect
from sdwan_plugin.devices.qoe_client import PlaywrightQoeClient
from sdwan_plugin.devices.sdwan_router import LinuxSdwanRouter
from sdwan_plugin.devices.streaming_server import LinuxStreamingServer
from sdwan_plugin.devices.traffic_controller import LinuxTrafficController
from sdwan_plugin.devices.traffic_generator import IperfTrafficGenerator


@hookimpl
def vitro_add_devices():
    """Register SD-WAN device types with Vitro."""
    return {
        "linux_sdwan_router": LinuxSdwanRouter,
        "linux_streaming_server": LinuxStreamingServer,
        "linux_traffic_controller": LinuxTrafficController,
        "linux_qoe_client": PlaywrightQoeClient,
        "iperf_traffic_generator": IperfTrafficGenerator,
    }
