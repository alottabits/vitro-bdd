"""Linux streaming-server device implementation.

Implements :class:`~testprotocols.StreamingServer` against a Linux
container running nginx (HLS proxy) + the
``boardfarm-bdd-components/streaming-server`` image, which ships an
idempotent FFmpeg + ``mc cp`` seeding script at
``/root/scripts/ensure_streaming_content.sh``.

Reference:
- /home/rjvisser/projects/req-tst/boardfarm-bdd-components/components/streaming-server/resources/scripts/ensure_streaming_content.sh
- /home/rjvisser/projects/req-tst/palco-bdd/docs/superpowers/specs/2026-04-19-streaming-server-template-and-driver.md
"""

from __future__ import annotations

import logging
import time
from argparse import Namespace

import pexpect
from palco import hookimpl
from palco.devices.base_devices.palco_device import PalcoDevice
from palco.libraries.palco_pexpect import PalcoPexpect

from ._connect import close_console, open_console

logger = logging.getLogger(__name__)

_SCRIPT_PATH = "/root/scripts/ensure_streaming_content.sh"
# Cold-path FFmpeg encodes 3x60s clips and uploads via mc cp. 300s leaves
# headroom for slow CI hosts; the retry mechanism stays scoped to its
# original purpose (network-race absorption with fast failures), rather
# than becoming a load-bearing FFmpeg-timing absorber that re-encodes
# from scratch on every retry.
_SCRIPT_TIMEOUT_S = 300
_RETRY_ATTEMPTS = 3
_RETRY_BACKOFF_S = 5


class LinuxStreamingServer(PalcoDevice):
    """Streaming-origin device backed by an nginx container fronting MinIO.

    Config keys (in addition to the standard LinuxDevice SSH keys):
        video_id: Default asset identifier seeded during configure.
                  Defaults to ``"default"`` if absent.
    """

    device_type = "linux_streaming_server"

    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        super().__init__(config, cmdline_args)
        self._video_id: str = config.get("video_id", "default")
        self._console: PalcoPexpect | None = None
        self.streaming_server = self._StreamingServerImpl(self)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    @hookimpl
    def palco_device_boot(self, config, cmdline_args, device_manager) -> None:
        """Connect and verify the in-image seeding script is present."""
        self._console = open_console(self._config, self._cmdline_args, name=self.device_name)
        check = self.execute_command(
            f"test -x {_SCRIPT_PATH} && echo SCRIPT_OK || echo SCRIPT_MISSING",
            timeout=10,
        )
        if "SCRIPT_OK" not in check:
            msg = (
                f"streaming-server image is missing {_SCRIPT_PATH} (output: "
                f"{check.strip()!r}); image too old or wrong"
            )
            raise RuntimeError(msg)
        logger.info("%s booted successfully", self.device_name)

    @hookimpl
    def palco_device_configure(self, config, cmdline_args, device_manager) -> None:
        """Ensure the configured video_id is seeded in MinIO."""
        self.streaming_server.ensure_content_available(self._video_id)
        logger.info("%s configured (video_id=%r)", self.device_name, self._video_id)

    def execute_command(self, cmd: str, timeout: int = -1) -> str:
        """Run a shell command on the connected console."""
        if self._console is None:
            msg = f"{self.device_name}: not connected"
            raise RuntimeError(msg)
        return self._console.execute_command(cmd, timeout=timeout)

    def get_interactive_consoles(self) -> dict[str, PalcoPexpect]:
        """Expose the device console for interactive debug sessions."""
        return {"console": self._console} if self._console else {}

    def close(self) -> None:
        """Disconnect."""
        close_console(self._console)
        self._console = None

    # ------------------------------------------------------------------
    # StreamingServer template implementation (inner class)
    # ------------------------------------------------------------------

    class _StreamingServerImpl:
        """Concrete StreamingServer compiled against LinuxStreamingServer."""

        def __init__(self, device: "LinuxStreamingServer") -> None:
            self._device = device

        def ensure_content_available(self, video_id: str = "default") -> None:
            """Run the in-image seeding script with retry-on-failure.

            The script is idempotent: when the asset is already in MinIO it
            exits 0 within ~1s. On a cold volume it generates HLS at
            360/720/1080p with FFmpeg and uploads via ``mc cp`` (~30-60s).

            Retries up to 3 times with 5s backoff to absorb the race
            between the orchestrator container attaching the OVS interfaces
            and MinIO becoming reachable from streaming-server.
            """
            device = self._device
            cmd = f"{_SCRIPT_PATH} {video_id}; echo SEED_EXIT=$?"
            last_reason = ""
            for attempt in range(1, _RETRY_ATTEMPTS + 1):
                try:
                    last_output = device.execute_command(
                        cmd,
                        timeout=_SCRIPT_TIMEOUT_S,
                    )
                    if "SEED_EXIT=0" in last_output:
                        logger.info(
                            "%s: ensured streaming content for %r (attempt %d/%d)",
                            device.device_name,
                            video_id,
                            attempt,
                            _RETRY_ATTEMPTS,
                        )
                        return
                    last_reason = f"non-zero exit; output tail: {last_output[-500:]!r}"
                except pexpect.exceptions.TIMEOUT:
                    last_reason = (
                        f"pexpect timeout after {_SCRIPT_TIMEOUT_S}s waiting "
                        f"for shell prompt"
                    )
                if attempt < _RETRY_ATTEMPTS:
                    logger.warning(
                        "%s: ensure_content_available attempt %d/%d failed "
                        "(%s); retrying in %ds.",
                        device.device_name,
                        attempt,
                        _RETRY_ATTEMPTS,
                        last_reason,
                        _RETRY_BACKOFF_S,
                    )
                    time.sleep(_RETRY_BACKOFF_S)
            msg = (
                f"streaming content seeding failed after {_RETRY_ATTEMPTS} "
                f"attempts. Last reason: {last_reason}"
            )
            raise RuntimeError(msg)
