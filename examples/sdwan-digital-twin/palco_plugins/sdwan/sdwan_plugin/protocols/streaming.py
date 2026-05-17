"""Plugin-local StreamingServerDevice archetype.

Aggregates the StreamingServer capability into a device-shaped Protocol
for the sdwan-digital-twin testbed. Defined here (rather than in
`testprotocols/devices/`) because:

  - The sdwan-digital-twin example is currently the only consumer.
  - The shape is minimal — a streaming server is just a thing that can
    advertise / serve content; further capabilities (ip_interface, pcap,
    file_transfer) might land later if a real consumer needs them.

Promotion candidate tracked in `testprotocols/GAPS.md`. When a second
consumer materialises and agrees on the shape, lift this into
`testprotocols/devices/infra.py` (or a new `streaming.py`) and remove
from here.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from testprotocols.devices import register_device_type
from testprotocols.streaming_server import StreamingServer


@runtime_checkable
class StreamingServerDevice(Protocol):
    """Streaming server device archetype — minimal black-box surface.

    A streaming server publishes content and lets QoE clients consume
    it. The mandatory surface is just the `streaming_server` capability
    namespace; no IP / DHCP / pcap requirement at this tier.
    """

    streaming_server: StreamingServer


register_device_type("linux_streaming_server", StreamingServerDevice)
