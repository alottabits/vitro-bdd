"""Connectivity glue for cpe-gateway testbed device drivers.

Wraps vitro's connection_factory in a small helper so each driver does
not repeat config-to-kwargs munging in its boot hook. Private to this
testbed by intent (the leading underscore is a no-export marker).

Supports three connection types:

* ``serial`` — the RPi CPE, reached over picocom on /dev/ttyUSB0. We
  do not pass `port` + `baudrate` to connection_factory directly;
  instead we build a `conn_command` like ``picocom -b 115200 /dev/ttyUSB0``
  which is what vitro's SerialConnection (a LocalCmd subclass) actually
  exec's. The CPE has no login (prplOS auto-logs root on the console),
  so ``login_to_server`` is a no-op for serial connections.
* ``authenticated_ssh`` — the Linux containers in the testbed (router,
  wan, lan, provisioner), reached over their mgmt-bridge IPs (192.168.55.x)
  with root/bigfoot1 per the boardfarm-bdd cpe-physical wiring.
* ``local_cmd`` — kept for parity with sibling examples; not used by
  any device in this example today.
"""

from __future__ import annotations

from argparse import Namespace
from typing import Any

from vitro.libraries.connection_factory import connection_factory
from vitro.libraries.vitro_pexpect import VitroPexpect

_DEFAULT_SHELL_PROMPT = r"[\w\-]+@[\w\-]+:[\w\-/~]+[#$]\s*"


def _normalize_prompt(value: object) -> list[str]:
    """Coerce config["shell_prompt"] into a list of regexes."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return value
    return [_DEFAULT_SHELL_PROMPT]


def open_console(
    config: dict, cmdline_args: Namespace, *, name: str
) -> VitroPexpect:
    """Open and authenticate a console for a cpe-gateway device.

    Returns a VitroPexpect ready for execute_command.
    """
    conn_type = config.get("connection_type", "authenticated_ssh")
    kwargs: dict[str, Any] = {
        "save_console_logs": getattr(cmdline_args, "save_console_logs", ""),
        "shell_prompt": _normalize_prompt(config.get("shell_prompt")),
    }
    login_password: str | None = None

    if conn_type == "serial":
        # vitro's SerialConnection takes a `conn_command` that it exec's locally
        # (e.g. picocom). Login is a no-op (the prplOS console auto-logs root).
        port = config["port"]
        baudrate = config.get("baudrate", 115200)
        kwargs["conn_command"] = f"picocom -b {baudrate} {port}"
    elif conn_type == "local_cmd":
        conn_cmd = config.get("conn_cmd") or []
        if conn_cmd:
            kwargs["conn_command"] = conn_cmd[0]
    else:
        kwargs.update(
            ip_addr=config["ipaddr"],
            port=config.get("port", 22),
            username=config["username"],
            password=config["password"],
        )
        login_password = config["password"]

    console = connection_factory(
        connection_type=conn_type,
        connection_name=f"{name}.console",
        **kwargs,
    )

    # For picocom-on-serial (conn_cmd starts with picocom): picocom
    # prints "Terminal ready" then waits silently. The remote shell
    # (prplOS, OpenWrt, etc.) doesn't re-emit its prompt without input,
    # so vitro's LocalCmd.login_to_server times out expecting the
    # prompt regex. Send a bare newline to wake the shell so its
    # prompt lands in the pexpect buffer before login_to_server runs.
    if conn_type == "local_cmd":
        conn_cmd = (config.get("conn_cmd") or [""])[0]
        if conn_cmd.startswith("picocom"):
            console.sendline("")

    console.login_to_server(password=login_password)
    console.execute_command("stty columns 400; export TERM=xterm")
    return console


def close_console(console: VitroPexpect | None) -> None:
    """Close an open console; no-op if already None."""
    if console is not None:
        console.close()
