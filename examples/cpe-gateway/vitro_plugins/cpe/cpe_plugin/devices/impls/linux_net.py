"""Linux network capability implementations."""

from __future__ import annotations

from typing import TYPE_CHECKING
from ipaddress import IPv4Address

from .. import _linux_iface as _iface

if TYPE_CHECKING:
    from vitro.libraries.vitro_pexpect import VitroPexpect


class LinuxIpInterfaceImpl:
    """Concrete IpInterface capability over the substrate's native methods."""

    def __init__(self, device) -> None:
        self._device = device

    def get_interface_ipv4addr(self, interface: str) -> str:
        return _iface.iface_ipv4(self._device._require_console(), interface)

    def get_interface_ipv6addr(self, interface: str) -> str:
        return _iface.iface_ipv6(self._device._require_console(), interface)

    def get_interface_link_local_ipv6addr(self, interface: str) -> str:
        return _iface.iface_link_local_ipv6(self._device._require_console(), interface)

    def get_interface_macaddr(self, interface: str) -> str:
        return _iface.iface_mac(self._device._require_console(), interface)

    def get_interface_mask(self, interface: str) -> str:
        return _iface.iface_mask(self._device._require_console(), interface)

    def is_link_up(
        self,
        interface: str,
        pattern: str = "BROADCAST,MULTICAST,UP",
    ) -> bool:
        return _iface.is_link_up(self._device._require_console(), interface, pattern)

    def set_link_state(self, interface: str, state: str) -> None:
        _iface.set_link_state(self._device._require_console(), interface, state)

    def set_static_ip(
        self,
        interface: str,
        ip_address: IPv4Address,
        netmask: IPv4Address,
    ) -> None:
        _iface.set_static_ip(self._device._require_console(), interface, ip_address, netmask)

    def remove_static_ip(self, interface: str) -> None:
        _iface.remove_static_ip(self._device._require_console(), interface)
