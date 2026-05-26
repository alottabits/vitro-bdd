"""NetworkEndpoint implementations for cpe-gateway drivers.

Each impl satisfies ``testprotocols.network_endpoint.NetworkEndpoint``
and encapsulates the resolution strategy a particular logical role
uses (live interface query for the CPE's WAN side, inventory metadata
for the WAN/LAN containers' data plane, etc.).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Any


class IpInterfaceEndpoint:
    """NetworkEndpoint backed by an ``IpInterface.get_interface_ipv4addr`` query.

    Used for endpoints whose IP is assigned dynamically (e.g. a CPE's
    WAN side after DHCP) — the live address is the source of truth.
    """

    def __init__(self, device: Any, iface_name: str) -> None:  # noqa: ANN401
        self._device = device
        self._iface_name = iface_name

    def get_ipv4_addr(self) -> str:
        return self._device.ip_interface.get_interface_ipv4addr(self._iface_name)


class InventoryDataPlaneEndpoint:
    """NetworkEndpoint backed by static inventory metadata.

    Used for endpoints with a pre-assigned, well-known data-plane
    address (the WAN container fixtures with ``ipv4_addr`` in
    inventory). Falls back to ``ipaddr`` if no data-plane address is
    declared, so containers that only have a management address still
    advertise *something* concrete.
    """

    def __init__(self, device: Any) -> None:  # noqa: ANN401
        self._device = device

    def get_ipv4_addr(self) -> str:
        config = self._device.config
        ip = config.get("ipv4_addr") or config.get("ipaddr")
        if not ip:
            raise RuntimeError(
                f"{self._device.device_name}: no ipv4_addr or ipaddr in inventory"
            )
        return str(ip)


class LiveInterfaceDataPlaneEndpoint(IpInterfaceEndpoint):
    """NetworkEndpoint resolved via a live ``IpInterface`` query.

    Used for endpoints whose data-plane address is DHCP-assigned at
    runtime — typically the LAN container, which gets its address from
    the CPE's DHCP server on the br-lan bridge. The interface name
    (commonly ``eth0`` for Docker containers) is supplied at
    construction time.
    """
