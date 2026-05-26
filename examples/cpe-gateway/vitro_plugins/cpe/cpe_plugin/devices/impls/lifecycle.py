"""DeviceLifecycle implementation for the RPi prplOS CPE.

Encapsulates the reboot + ACS-confirmation pattern that originally lived
inline in ``RpiPrplosCpe.vitro_device_boot``. Step defs and the
device-boot hook share this impl so the verification timeline is
consistent: a wall-clock timestamp captured *before* the ``reboot``
command is sent, then a poll of the ACS until its ``last_boot_time``
for this CPE is strictly later than that timestamp.

Using a local baseline (rather than a pre-reboot ACS read) means:
- no extra ACS round-trip before the reset is issued,
- no fallback path for "what if the ACS had no prior record",
- the same logic works whether the CPE has informed before or not.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# Default deadlines if the caller doesn't override. Composed of:
# (a) CPE shutdown + boot to userspace (~30–60s for prplOS),
# (b) network up + DHCP lease on WAN (~5–15s),
# (c) iCWMPD init + first Inform (~10–20s).
_DEFAULT_WAIT_TIMEOUT_S: int = 240
_REBOOT_SETTLE_S: int = 15
_ACS_REG_POLL_S: int = 5


class AcsRebootDeviceLifecycle:
    """DeviceLifecycle backed by ACS-side Boot Inform verification.

    ``reset()`` captures a wall-clock baseline and issues the reboot.
    ``wait_for_boot()`` polls the ACS until the CPE's
    ``last_boot_time`` is strictly later than that baseline — proving
    the Boot Inform we observe arrived from the reboot *we* issued, not
    a stale record kept by the ACS from before.
    """

    def __init__(self, device: Any) -> None:  # noqa: ANN401
        self._device = device
        self._reboot_issued_at: datetime | None = None

    # ------------------------------------------------------------------
    # DeviceLifecycle surface
    # ------------------------------------------------------------------

    def reset(self, method: str | None = None) -> None:
        """Capture the pre-reboot baseline and trigger a console-issued reboot.

        ``method`` is reserved for future use (e.g. ``"tr069"`` for
        ACS-initiated reboot); the cpe-gateway scope is console-only.
        """
        # Capture BEFORE issuing the command — the matching wait_for_boot
        # call asserts ``last_boot_time > self._reboot_issued_at``, so
        # this must be the earliest possible reference point.
        self._reboot_issued_at = datetime.now(timezone.utc)
        logger.info(
            "%s: reboot issued at %s (method=%r)",
            self._device.device_name,
            self._reboot_issued_at.isoformat(timespec="seconds"),
            method,
        )
        self._device.execute_command("reboot")

    def wait_for_boot(self, timeout_s: int | None = None) -> None:
        """Poll the ACS until a Boot Inform postdating the last reset arrives.

        Raises ``RuntimeError`` if ``reset()`` has not been called first,
        ``RuntimeError`` if no ACS device is attached, and
        ``TimeoutError`` if the post-reboot Boot Inform doesn't arrive
        within *timeout_s* (or the default deadline when ``None``).
        """
        if self._reboot_issued_at is None:
            raise RuntimeError(
                f"{self._device.device_name}: wait_for_boot called without a "
                f"prior reset() — no baseline timestamp to compare against"
            )
        acs = getattr(self._device, "_acs", None)
        if acs is None:
            raise RuntimeError(
                f"{self._device.device_name}: no ACS attached on the driver "
                f"(set ``self._acs`` during ``vitro_device_boot``); cannot "
                f"verify reboot via Boot Inform"
            )

        deadline_s = timeout_s if timeout_s is not None else _DEFAULT_WAIT_TIMEOUT_S
        baseline = self._reboot_issued_at
        cpe_id = self._device.tr069_client.get_id()

        logger.info(
            "%s: waiting up to %ds for post-reboot Boot Inform (baseline=%s)",
            self._device.device_name,
            deadline_s,
            baseline.isoformat(timespec="seconds"),
        )

        # Give the reboot a moment to start before the first ACS poll;
        # cap the settle by the deadline so a short SLA still terminates.
        settle = min(_REBOOT_SETTLE_S, max(0, deadline_s - 1))
        time.sleep(settle)

        started = time.monotonic()
        poll_until = started + (deadline_s - settle)
        while time.monotonic() < poll_until:
            try:
                status = acs.tr069_server.get_cpe_connection_status(cpe_id)
            except Exception as exc:  # noqa: BLE001
                logger.debug(
                    "%s: get_cpe_connection_status raised %s",
                    self._device.device_name,
                    exc,
                )
                time.sleep(_ACS_REG_POLL_S)
                continue

            if status.last_boot_time and status.last_boot_time > baseline:
                logger.info(
                    "%s: post-reboot Boot Inform observed "
                    "(last_boot_time=%s > baseline=%s, ~%.0fs elapsed)",
                    self._device.device_name,
                    status.last_boot_time.isoformat(timespec="seconds"),
                    baseline.isoformat(timespec="seconds"),
                    settle + (time.monotonic() - started),
                )
                # Hand off to the driver for any console re-activation it
                # needs to do — purely opportunistic; failures here are
                # logged by the driver, not raised.
                activator = getattr(self._device, "_activate_console_post_reboot", None)
                if callable(activator):
                    activator()
                return
            time.sleep(_ACS_REG_POLL_S)

        raise TimeoutError(
            f"{self._device.device_name}: no post-reboot Boot Inform with "
            f"last_boot_time > {baseline.isoformat()} arrived within "
            f"{deadline_s}s"
        )

    # ------------------------------------------------------------------
    # Unused-yet surface (out of cpe-gateway scope)
    # ------------------------------------------------------------------

    def verify_cpe_is_booting(self) -> None:
        raise NotImplementedError(
            "verify_cpe_is_booting is out of cpe-gateway scope — reset() "
            "+ wait_for_boot() is the supported reboot flow"
        )

    def factory_reset(self, method: str | None = None) -> bool:
        raise NotImplementedError("factory_reset is out of cpe-gateway scope")

    def finalize_boot(self) -> bool:
        raise NotImplementedError("finalize_boot is out of cpe-gateway scope")
