"""Linux interface + DHCP helpers for SDWAN testbed drivers.

Functions accept an already-connected VitroPexpect console as their
first positional argument. Drivers re-expose these as instance methods
(thin pass-throughs) so their nested IpInterface template implementations
keep working without changes.

Method names mirror the standard Linux ip / dhclient command surface.
"""

from __future__ import annotations

import re
from ipaddress import IPv4Address, IPv6Interface

import pexpect

from vitro.libraries.vitro_pexpect import VitroPexpect

_MAC_RE = r"([0-9a-f]{2}(?::[0-9a-f]{2}){5})"


def _ip_addrs(console: VitroPexpect, interface: str, *, ipv6: bool) -> list[str]:
    prefix = "inet6" if ipv6 else "inet"
    ip_regex = prefix + r"\s(?:addr:)?\s*([^\s/]+)"
    output = console.execute_command(f"ifconfig {interface}")
    return re.findall(ip_regex, output)


def iface_ipv4(console: VitroPexpect, interface: str) -> str:
    """First IPv4 address on `interface`, or "" if none."""
    ips = _ip_addrs(console, interface, ipv6=False)
    return ips[0] if ips else ""


def iface_ipv6(
    console: VitroPexpect, interface: str, address_type: str = "global"
) -> str:
    """First IPv6 address of the requested scope, or "" if none.

    `address_type` matches IPv6Interface.is_* property names with `-` → `_`,
    e.g., "global", "link-local", "private".
    """
    address_type = address_type.replace("-", "_")
    ips = _ip_addrs(console, interface, ipv6=True)
    return next(
        (
            ip
            for ip in ips
            if getattr(IPv6Interface(ip), f"is_{address_type}")
        ),
        "",
    )


def iface_link_local_ipv6(console: VitroPexpect, interface: str) -> str:
    """IPv6 link-local address of `interface`."""
    return iface_ipv6(console, interface, address_type="link-local")


def iface_mac(console: VitroPexpect, interface: str) -> str:
    """MAC address of `interface`."""
    console.sendline(f"cat /sys/class/net/{interface}/address | \\")
    console.sendline("awk '{print \"bft_macaddr : \"$1}'")
    console.expect(f"bft_macaddr : {_MAC_RE}")
    match = console.match
    if match is None or not hasattr(match, "group"):
        msg = f"Failed to match MAC address for interface {interface}"
        raise RuntimeError(msg)
    mac: str = match.group(1)
    console.expect(console._shell_prompt)
    return mac


def iface_mask(console: VitroPexpect, interface: str) -> str:
    """Subnet mask of `interface` (legacy netmask form)."""
    match = re.search(
        r"(?:net)?[Mm]ask\s+(\S+)",
        console.execute_command(f"ifconfig {interface}"),
    )
    if match is None:
        msg = f"Failed to parse netmask from ifconfig output for {interface}"
        raise RuntimeError(msg)
    return match.group(1)


def is_link_up(
    console: VitroPexpect,
    interface: str,
    pattern: str = "BROADCAST,MULTICAST,UP",
) -> bool:
    """True if `pattern` appears in `ip link show <interface>`."""
    return pattern in console.execute_command(f"ip link show {interface}")


def set_link_state(console: VitroPexpect, interface: str, state: str) -> None:
    """Set link state to "up" or "down" via `ip link set`."""
    console.sudo_sendline(f"ip link set {interface} {state}")
    console.expect(console._shell_prompt)


def set_interface_mtu(console: VitroPexpect, interface: str, mtu: int) -> None:
    """Set the interface MTU via `ip link set ... mtu`."""
    console.sudo_sendline(f"ip link set {interface} mtu {mtu}")
    console.expect(console._shell_prompt)


def release_dhcp(console: VitroPexpect, interface: str) -> None:
    """Release the IPv4 lease on `interface` via `dhclient -r`."""
    console.sudo_sendline(f"dhclient -r {interface}")
    console.expect(console._shell_prompt)


def renew_dhcp(console: VitroPexpect, interface: str) -> None:
    """Renew the IPv4 lease on `interface` via `dhclient -v`."""
    console.sudo_sendline(f"dhclient -v {interface}")
    if console.expect([pexpect.TIMEOUT, *console._shell_prompt], timeout=30) == 0:
        console.sendcontrol("c")
        console.expect(console._shell_prompt)


def release_ipv6(
    console: VitroPexpect, interface: str, stateless: bool = False
) -> None:
    """Release the IPv6 lease on `interface` via `dhclient -r`."""
    mode = "-S" if stateless else "-6"
    console.sudo_sendline(f"dhclient {mode} -r {interface}")
    console.expect(console._shell_prompt)


def renew_ipv6(
    console: VitroPexpect, interface: str, stateless: bool = False
) -> None:
    """Renew the IPv6 lease on `interface` via `dhclient -v`."""
    mode = "-S" if stateless else "-6"
    console.sudo_sendline(f"dhclient {mode} -v {interface}")
    if console.expect([pexpect.TIMEOUT, *console._shell_prompt], timeout=15) == 0:
        console.sendcontrol("c")
        console.expect(console._shell_prompt)


def set_static_ip(
    console: VitroPexpect,
    interface: str,
    ip_address: IPv4Address,
    netmask: IPv4Address,
) -> None:
    """Assign a static IPv4 address + netmask to `interface` via ifconfig."""
    console.execute_command(f"ifconfig {interface} {ip_address} netmask {netmask} up")


def remove_static_ip(console: VitroPexpect, interface: str) -> None:
    """Flush all addresses from `interface`. Raises if a v4 address remains."""
    console.execute_command(f"ip addr flush dev {interface}")
    ip = iface_ipv4(console, interface)
    if ip:
        msg = f"IP removal failed: running IP is still {ip}"
        raise RuntimeError(msg)


def start_tcpdump(
    console: VitroPexpect,
    interface: str,
    port: str | None,
    output_file: str = "pkt_capture.pcap",
    filters: dict[str, str] | None = None,
    additional_filters: str | None = "",
) -> str:
    """Start a backgrounded tcpdump capture; returns the shell PID."""
    command = f"tcpdump -U -i {interface} -n -w {output_file} "
    filter_str = (
        " ".join([" ".join(i) for i in filters.items()])
        if filters is not None
        else ""
    )
    filter_str += additional_filters or ""
    if port:
        output = console.execute_command(
            f"{command} 'portrange {port}' {filter_str} &"
        )
    else:
        output = console.execute_command(f"{command} {filter_str} &")
    if console.expect_exact([f"tcpdump: listening on {interface}", pexpect.TIMEOUT]):
        msg = f"Failed to start tcpdump on {interface}"
        raise ValueError(msg)
    pid_match = re.search(r"(\[\d+\]\s(\d+))", output)
    if pid_match is None:
        msg = f"Failed to extract tcpdump PID from output: {output!r}"
        raise RuntimeError(msg)
    return pid_match[2]


def stop_tcpdump(console: VitroPexpect, process_id: str) -> None:
    """Stop a tcpdump previously started by `start_tcpdump`."""
    output = console.execute_command(f"kill {process_id}")
    if "packets captured" not in output:
        idx = console.expect_exact(["captured", pexpect.TIMEOUT])
        if idx:
            msg = f"Failed to stop tcpdump process with PID {process_id}"
            raise ValueError(msg)
    console.execute_command("sync")


def tshark_read_pcap(
    console: VitroPexpect,
    fname: str,
    additional_args: str | None = None,
    timeout: int = 30,
    rm_pcap: bool = False,
) -> str:
    """Run `tshark -r fname [additional_args]` and return the captured output.

    Raises FileNotFoundError if tshark reports the pcap is missing.
    Raises RuntimeError on invalid filter syntax.
    When `rm_pcap=True`, deletes the pcap from the device after reading.
    """
    read_command = f"tshark -r {fname} "
    if additional_args:
        read_command += additional_args
    console.sudo_sendline(read_command)
    console.expect(console._shell_prompt, timeout=timeout)
    output = str(console.before)
    if f'The file "{fname}" doesn\'t exist' in output:
        msg = f"pcap file not found {fname}"
        raise FileNotFoundError(msg)
    if "was unexpected in this context" in output:
        msg = f"Invalid filters for tshark read, review additional_args={additional_args}"
        raise RuntimeError(msg)
    if rm_pcap:
        console.sudo_sendline(f"rm {fname}")
        console.expect(console._shell_prompt)
    return output
