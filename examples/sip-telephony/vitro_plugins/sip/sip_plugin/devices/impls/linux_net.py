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

    def get_interface_mtu_size(self, interface: str) -> int:
        output = self._device.execute_command(f"cat /sys/class/net/{interface}/mtu")
        return int(output.strip())

    def is_link_up(
        self,
        interface: str,
        pattern: str = "BROADCAST,MULTICAST,UP",
    ) -> bool:
        return _iface.is_link_up(self._device._require_console(), interface, pattern)

    def set_link_state(self, interface: str, state: str) -> None:
        _iface.set_link_state(self._device._require_console(), interface, state)

    def set_interface_mtu_size(self, interface: str, mtu: int) -> None:
        _iface.set_interface_mtu(self._device._require_console(), interface, mtu)

    def enable_ipv6(self) -> None:
        self._device.execute_command("sysctl -w net.ipv6.conf.all.disable_ipv6=0")

    def disable_ipv6(self) -> None:
        self._device.execute_command("sysctl -w net.ipv6.conf.all.disable_ipv6=1")

    def set_static_ip(
        self,
        interface: str,
        ip_address: IPv4Address,
        netmask: IPv4Address,
    ) -> None:
        _iface.set_static_ip(self._device._require_console(), interface, ip_address, netmask)

    def remove_static_ip(self, interface: str) -> None:
        _iface.remove_static_ip(self._device._require_console(), interface)


class LinuxDhcpClientImpl:
    """Concrete DhcpClient capability over the substrate's native methods."""

    def __init__(self, device) -> None:
        self._device = device

    def release_dhcp(self, interface: str) -> None:
        _iface.release_dhcp(self._device._require_console(), interface)

    def renew_dhcp(self, interface: str) -> None:
        _iface.renew_dhcp(self._device._require_console(), interface)

    def release_ipv6(self, interface: str, stateless: bool = False) -> None:
        _iface.release_ipv6(self._device._require_console(), interface, stateless)

    def renew_ipv6(self, interface: str, stateless: bool = False) -> None:
        _iface.renew_ipv6(self._device._require_console(), interface, stateless)


class LinuxPcapCaptureImpl:
    """Concrete PcapCapture capability over the substrate's native methods."""

    def __init__(self, device) -> None:
        self._device = device

    def start_tcpdump(
        self,
        interface: str,
        port: str | None,
        output_file: str = "pkt_capture.pcap",
        filters: dict[str, str] | None = None,
        additional_filters: str | None = "",
    ) -> str:
        return _iface.start_tcpdump(
            self._device._require_console(),
            interface,
            port,
            output_file=output_file,
            filters=filters,
            additional_filters=additional_filters,
        )

    def stop_tcpdump(self, process_id: str) -> None:
        _iface.stop_tcpdump(self._device._require_console(), process_id)

    def tshark_read_pcap(
        self,
        fname: str,
        additional_args: str | None = None,
        timeout: int = 30,
        rm_pcap: bool = False,
    ) -> str:
        return _iface.tshark_read_pcap(
            self._device._require_console(), fname, additional_args, timeout, rm_pcap
        )


class LinuxFileTransferImpl:
    """Concrete FileTransfer capability over the substrate's native methods."""

    def __init__(self, device) -> None:
        self._device = device

    def delete_file(self, filename: str) -> None:
        _iface.delete_file(self._device._require_console(), filename)

    def scp_device_file_to_local(self, local_path: str, source_path: str) -> None:
        from .._connect import copy_file_from_device
        copy_file_from_device(
            self._device._config,
            self._device._cmdline_args,
            local_path,
            source_path,
            name=self._device.device_name
        )
