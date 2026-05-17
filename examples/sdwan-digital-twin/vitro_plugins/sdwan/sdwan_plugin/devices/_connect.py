"""Connectivity glue for SDWAN testbed device drivers.

Wraps vitro's connection_factory in a small helper so each SDWAN driver
does not repeat config-to-kwargs munging in its boot hook. Private to
this testbed by intent (the leading underscore is a no-export marker).
"""

from __future__ import annotations

from argparse import Namespace
from typing import Any

from vitro.libraries.connection_factory import connection_factory
from vitro.libraries.vitro_pexpect import VitroPexpect

_DEFAULT_SHELL_PROMPT = r"[\w\-]+@[\w\-]+:[\w\-/~]+[#$]\s*"


def _normalize_prompt(value: object) -> list[str]:
    """Coerce config["shell_prompt"] into a list of regexes (LinuxDevice's rule)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return value
    return [_DEFAULT_SHELL_PROMPT]


def open_console(
    config: dict, cmdline_args: Namespace, *, name: str
) -> VitroPexpect:
    """Open and authenticate a console for an SDWAN-testbed device.

    Supports the connection types the SDWAN testbed uses: authenticated_ssh
    (the default) and local_cmd (e.g., docker exec). Returns a logged-in
    VitroPexpect ready for execute_command.
    """
    conn_type = config.get("connection_type", "authenticated_ssh")
    kwargs: dict[str, Any] = {
        "save_console_logs": getattr(cmdline_args, "save_console_logs", ""),
        "shell_prompt": _normalize_prompt(config.get("shell_prompt")),
    }
    if conn_type == "local_cmd":
        conn_cmd = config.get("conn_cmd") or []
        if conn_cmd:
            kwargs["conn_command"] = conn_cmd[0]
        login_password: str | None = None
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
    console.login_to_server(password=login_password)
    console.execute_command("stty columns 400; export TERM=xterm")
    return console


def close_console(console: VitroPexpect | None) -> None:
    """Close an open console; no-op if already None."""
    if console is not None:
        console.close()
