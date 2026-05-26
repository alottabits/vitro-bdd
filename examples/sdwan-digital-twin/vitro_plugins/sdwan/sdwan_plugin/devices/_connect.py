"""Connectivity glue for SDWAN testbed device drivers.

Wraps vitro's connection_factory in a small helper so each SDWAN driver
does not repeat config-to-kwargs munging in its boot hook. Private to
this testbed by intent (the leading underscore is a no-export marker).
"""

from __future__ import annotations

import re
import subprocess
from argparse import Namespace
from typing import Any

import pexpect
from vitro.exceptions import SCPConnectionError
from vitro.libraries.connection_factory import connection_factory
from vitro.libraries.connections.local_cmd import LocalCmd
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


def copy_file_from_device(
    config: dict, cmdline_args: Namespace, local_path: str, source_path: str, *, name: str
) -> None:
    """Copy a file from the device to local.

    Supports local_cmd (via docker cp) and authenticated_ssh (via scp).
    """
    conn_type = config.get("connection_type", "authenticated_ssh")

    if conn_type in ("local_cmd", "docker_exec"):
        conn_cmd = config.get("conn_cmd") or []
        cmd_str = conn_cmd[0] if conn_cmd else ""
        m = re.search(r"docker exec\s+(?:-[a-zA-Z]+\s+)*([^\s]+)", cmd_str)
        if m:
            container = m.group(1)
            subprocess.run(
                ["docker", "cp", f"{container}:{source_path}", local_path],
                check=True,
            )
            return
        raise NotImplementedError(f"File transfer not implemented for local_cmd: {cmd_str}")
    else:
        username = config["username"]
        password = config["password"]
        ipaddr = config["ipaddr"]
        port = config.get("port", "22")
        prompt = _normalize_prompt(config.get("shell_prompt"))
        remote = f"{username}@{ipaddr}:{source_path}"
        args = [
            f"-P {port}",
            "-o StrictHostKeyChecking=no",
            "-o UserKnownHostsFile=/dev/null",
            "-o ServerAliveInterval=60",
            "-o ServerAliveCountMax=5",
            remote,
            local_path,
        ]
        session = LocalCmd(
            f"{name}.scp",
            "scp",
            save_console_logs=getattr(cmdline_args, "save_console_logs", ""),
            args=args,
            shell_prompt=prompt,
        )
        session.setwinsize(24, 80)
        match_index = session.expect(
            [" password:", r"\d+%", pexpect.TIMEOUT, pexpect.EOF],
            timeout=20,
        )
        if match_index in (2, 3):
            raise SCPConnectionError(f"Failed to perform SCP from {remote} to {local_path}")
        if match_index == 0:
            session.sendline(password)
        session.expect(pexpect.EOF, timeout=90)
        if session.wait() != 0:
            raise SCPConnectionError(f"Failed to SCP file from {remote} to {local_path}")


def write_file_to_device(
    config: dict, cmdline_args: Namespace, content: str, remote_path: str, *, name: str
) -> None:
    """Write content to a file on the device.

    Supports local_cmd (via docker exec) and authenticated_ssh (via scp).
    """
    conn_type = config.get("connection_type", "authenticated_ssh")

    if conn_type in ("local_cmd", "docker_exec"):
        conn_cmd = config.get("conn_cmd") or []
        cmd_str = conn_cmd[0] if conn_cmd else ""
        m = re.search(r"docker exec\s+(?:-[a-zA-Z]+\s+)*([^\s]+)", cmd_str)
        if m:
            container = m.group(1)
            dir_path = remote_path.rsplit("/", 1)[0] if "/" in remote_path else "."
            subprocess.run(["docker", "exec", container, "mkdir", "-p", dir_path], check=True)
            subprocess.run(
                ["docker", "exec", "-i", container, "sh", "-c", f"cat > {remote_path}"],
                input=content.encode("utf-8"),
                check=True,
            )
            return
        raise NotImplementedError(f"File writing not implemented for local_cmd: {cmd_str}")
    else:
        import tempfile
        import os
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(content.encode("utf-8"))
            tmp_path = f.name
        try:
            username = config["username"]
            password = config["password"]
            ipaddr = config["ipaddr"]
            port = config.get("port", "22")
            prompt = _normalize_prompt(config.get("shell_prompt"))
            remote = f"{username}@{ipaddr}:{remote_path}"
            args = [
                f"-P {port}",
                "-o StrictHostKeyChecking=no",
                "-o UserKnownHostsFile=/dev/null",
                "-o ServerAliveInterval=60",
                "-o ServerAliveCountMax=5",
                tmp_path,
                remote,
            ]
            session = LocalCmd(
                f"{name}.scp",
                "scp",
                save_console_logs=getattr(cmdline_args, "save_console_logs", ""),
                args=args,
                shell_prompt=prompt,
            )
            session.setwinsize(24, 80)
            match_index = session.expect(
                [" password:", r"\d+%", pexpect.TIMEOUT, pexpect.EOF],
                timeout=20,
            )
            if match_index in (2, 3):
                raise SCPConnectionError(f"Failed to perform SCP from {tmp_path} to {remote}")
            if match_index == 0:
                session.sendline(password)
            session.expect(pexpect.EOF, timeout=90)
            if session.wait() != 0:
                raise SCPConnectionError(f"Failed to SCP file from {tmp_path} to {remote}")
        finally:
            os.unlink(tmp_path)
