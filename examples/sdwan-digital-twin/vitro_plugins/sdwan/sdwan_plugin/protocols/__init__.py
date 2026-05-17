"""Plugin-local device archetype Protocols for the SD-WAN digital twin testbed.

Plugin-local archetypes live here when:
1. The shape is testbed-specific and doesn't merit promotion to the
   industry-standard tier in `testprotocols/devices/`.
2. The shape is a candidate for future promotion but needs at least a
   second consumer to confirm the design before landing in commons.

When two consumers agree on a shape, promote it to
`testprotocols/devices/<file>.py` (and remove from here) per the
architecture's three-tier scope rule.
"""

from sdwan_plugin.protocols.streaming import StreamingServerDevice

__all__ = ["StreamingServerDevice"]
