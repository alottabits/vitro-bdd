"""Per-capability implementations for the GenieACS-backed ACS driver.

Ports the GenieACS NBI REST + RPC logic from
``boardfarm/boardfarm3/devices/genie_acs.py`` (class ``GenieAcsNBI``,
lines 44–498). The boardfarm class hierarchy doesn't translate
(boardfarm's ``LinuxDevice`` becomes vitro's ``VitroDevice``;
boardfarm's ``ACSNBI`` template becomes the per-method signatures in
``testprotocols.tr069_server.Tr069Server``) so we adapt rather than
subclass.

Method signatures match ``testprotocols.tr069_server.Tr069Server``
exactly — re-read that file before changing any signature.

Methods that are unimplemented in the boardfarm reference (GPA, SPA,
FactoryReset, GetRPCMethods) stay ``NotImplementedError`` with a clear
message; AddObject / DelObject / GPN we implement here because the
demo's "Python access to the CPE via the ACS" story needs them.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from time import time as time_now
from typing import Any
from urllib.parse import quote, urlencode, urljoin

import httpx

from testprotocols.models.tr069 import CpeConnectionStatus

logger = logging.getLogger(__name__)

# Default per-request timeout for NBI calls (seconds). Mirrors boardfarm's
# _DEFAULT_TIMEOUT = 60 * 2.
_DEFAULT_TIMEOUT = 120

# Delay after a connection-request POST before reading the device record back.
# Without this the GET races the CPE's response to the connection-request and
# returns the pre-RPC state. Boardfarm uses 3.0s; we keep the same.
_POST_TASK_SETTLE_S = 3.0


class GenieacsTr069Server:
    """Implements ``testprotocols.tr069_server.Tr069Server`` over the GenieACS NBI.

    The CPE id can be passed explicitly to every method; if omitted we
    fall back to ``self._default_cpe_id`` (set by the parent device's
    boot hook from the ``cwmp_device_id`` inventory field on the CPE).
    """

    def __init__(self, device: Any) -> None:
        self._device = device
        self._default_cpe_id: str | None = None
        self._client: httpx.Client | None = None

    # ------------------------------------------------------------------
    # HTTP client + helpers (ported from boardfarm's _request_get/_request_post)
    # ------------------------------------------------------------------

    @property
    def _base_url(self) -> str:
        # Set on the parent device in __init__; never None at call time.
        return self._device._acs_url

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=_DEFAULT_TIMEOUT)
        return self._client

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None

    def _resolve_cpe_id(self, cpe_id: str | None) -> str:
        cid = cpe_id if cpe_id is not None else self._default_cpe_id
        if not cid:
            raise ValueError("cpe_id is required (none provided and no default set)")
        return cid

    def _post_task(
        self,
        cpe_id: str,
        body: dict[str, Any],
        timeout: int | None = None,
    ) -> Any:
        """POST a task to GenieACS's /devices/{id}/tasks endpoint.

        The trailing ``?connection_request=`` query (note the equals sign)
        tells GenieACS to fire a connection-request to the CPE immediately
        so the task executes on the current session, not the next periodic
        Inform. Matches boardfarm's _request_post conn_request=True path.
        """
        url = urljoin(
            self._base_url,
            f"/devices/{quote(cpe_id)}/tasks?connection_request=",
        )
        try:
            resp = self.client.post(url, json=body, timeout=timeout or _DEFAULT_TIMEOUT)
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            body_preview = exc.response.text[:200] if exc.response is not None else ""
            logger.error(
                "GenieACS task POST failed: %s %s — %s",
                exc.response.status_code if exc.response is not None else "?",
                url,
                body_preview,
            )
            raise ConnectionError(f"GenieACS task POST {url}: {exc}") from exc
        except (httpx.ConnectError, httpx.HTTPError) as exc:
            raise ConnectionError(f"GenieACS task POST {url}: {exc}") from exc
        try:
            return resp.json()
        except ValueError:
            return None

    def _get_json(self, path: str, timeout: int | None = None) -> Any:
        """GET a GenieACS NBI endpoint and return parsed JSON.

        Caller is responsible for URL-quoting any path segments. ``path``
        is treated relative to the NBI base URL.
        """
        url = urljoin(self._base_url, path)
        try:
            resp = self.client.get(url, timeout=timeout or _DEFAULT_TIMEOUT)
            resp.raise_for_status()
        except (httpx.ConnectError, httpx.HTTPError) as exc:
            raise ConnectionError(f"GenieACS GET {url}: {exc}") from exc
        return resp.json()

    @staticmethod
    def _flatten_device_doc(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Flatten a GenieACS device document to {full.path: leaf_dict}.

        GenieACS 1.2+ returns parameters as a nested tree under the
        ``Device`` key. Each leaf is a dict with ``_value`` / ``_type`` /
        ``_timestamp`` / ``_writable`` keys; intermediate objects have
        ``_object: True``. We walk the tree and emit dotted-path keys
        for the leaves so callers can look up by TR-181 path directly.
        """
        out: dict[str, dict[str, Any]] = {}

        def _walk(prefix: str, node: dict[str, Any]) -> None:
            for k, v in node.items():
                if k.startswith("_"):
                    continue
                if isinstance(v, dict):
                    if "_value" in v or "_type" in v:
                        out[prefix + k if prefix else k] = v
                    else:
                        _walk(f"{prefix}{k}.", v)

        if "Device" in doc:
            _walk("Device.", doc["Device"])
        return out

    # ------------------------------------------------------------------
    # CWMP RPCs (Task 10 — core)
    # ------------------------------------------------------------------

    def GPV(self, param, timeout=None, cpe_id=None):
        """GetParameterValues: POST a getParameterValues task, then read back.

        Ports boardfarm's GPV: posts the task with connection_request so
        the CPE responds immediately, waits a few seconds for the values
        to land in the device record, then GETs /devices?query=...&projection=...
        and converts to the {key, value, type} triples the Tr069Server
        Protocol declares as the return shape.
        """
        cid = self._resolve_cpe_id(cpe_id)
        params = [param] if isinstance(param, str) else list(param)

        self._post_task(
            cid,
            {"name": "getParameterValues", "parameterNames": params},
            timeout=timeout,
        )

        # Race-window the boardfarm reference also accepts: the GET can
        # arrive before the CPE's response to connection-request lands in
        # Mongo. Sleep briefly to let the values settle.
        time.sleep(_POST_TASK_SETTLE_S)

        query = quote(json.dumps({"_id": cid}), safe="")
        projection = ",".join(params)
        doc_list = self._get_json(
            f"/devices?query={query}&projection={quote(projection, safe=',.')}",
            timeout=timeout,
        )
        if not doc_list:
            return []
        flat = self._flatten_device_doc(doc_list[0])
        out: list[dict[str, Any]] = []
        for name in params:
            leaf = flat.get(name)
            if leaf is None:
                continue
            out.append(
                {
                    "key": name,
                    "value": leaf.get("_value"),
                    "type": leaf.get("_type", ""),
                }
            )
        return out

    def SPV(self, param_value, timeout=None, cpe_id=None) -> int:
        """SetParameterValues. Returns 0 on success, 1 on empty response (boardfarm convention)."""
        cid = self._resolve_cpe_id(cpe_id)

        # boardfarm encodes either {"name": value, ...} or [{"name": value}, ...]
        # as [[name, value], ...] tuples in the GenieACS task body.
        pairs: list[list[Any]] = []
        if isinstance(param_value, dict):
            for k, v in param_value.items():
                pairs.append([k, v])
        else:
            for item in param_value:
                if isinstance(item, dict):
                    for k, v in item.items():
                        pairs.append([k, v])

        resp = self._post_task(
            cid,
            {"name": "setParameterValues", "parameterValues": pairs},
            timeout=timeout,
        )
        return 0 if resp else 1

    def AddObject(self, param: str, param_key: str = "", cpe_id=None):
        """AddObject: POST {"name": "addObject", "objectName": param}.

        param_key is accepted for protocol parity with the CWMP RPC but
        ignored by GenieACS (the NBI doesn't expose it; assignment of
        the new instance number is server-side).
        """
        cid = self._resolve_cpe_id(cpe_id)
        resp = self._post_task(cid, {"name": "addObject", "objectName": param})
        return resp if isinstance(resp, list) else [resp] if resp else []

    def DelObject(self, param: str, param_key: str = "", cpe_id=None):
        """DeleteObject: POST {"name": "deleteObject", "objectName": param}."""
        cid = self._resolve_cpe_id(cpe_id)
        resp = self._post_task(cid, {"name": "deleteObject", "objectName": param})
        return resp if isinstance(resp, list) else [resp] if resp else []

    def Reboot(self, CommandKey: str = "reboot", cpe_id=None):
        """Reboot RPC. CommandKey is included in the task body (boardfarm parity)."""
        cid = self._resolve_cpe_id(cpe_id)
        self._post_task(
            cid,
            {"name": "reboot", "commandKey": CommandKey},
            timeout=30,
        )
        logger.info("Reboot task queued for CPE %s (CommandKey=%s)", cid, CommandKey)
        return []

    # ------------------------------------------------------------------
    # CWMP RPCs (Task 11 — remaining)
    # ------------------------------------------------------------------

    def GPA(self, param: str, cpe_id=None):
        raise NotImplementedError(
            "GPA: not implemented in the boardfarm reference; add when needed"
        )

    def SPA(
        self,
        param,
        notification_param: bool = True,
        access_param: bool = False,
        access_list=None,
        cpe_id=None,
    ):
        raise NotImplementedError(
            "SPA: not implemented in the boardfarm reference; add when needed"
        )

    def FactoryReset(self, cpe_id=None):
        raise NotImplementedError(
            "FactoryReset: not implemented in the boardfarm reference"
        )

    def GPN(self, param: str, next_level: bool, timeout=None, cpe_id=None):
        """GetParameterNames-equivalent: POST a refreshObject task and
        read back which TR-181 paths populated.

        GenieACS's NBI doesn't expose CWMP GPN directly — the closest
        primitive is the ``refreshObject`` task, which makes GenieACS
        walk the subtree on the CPE and populate the device record.
        We translate that back to the CWMP GPN return shape: list of
        ``{name, writable}`` dicts per the boardfarm template.

        ``next_level`` is accepted for protocol parity; refreshObject
        always walks deep, so ``next_level=False`` yields the same data
        as ``next_level=True`` from this code's perspective.
        """
        cid = self._resolve_cpe_id(cpe_id)
        self._post_task(
            cid, {"name": "refreshObject", "objectName": param}, timeout=timeout
        )
        time.sleep(_POST_TASK_SETTLE_S)

        query = quote(json.dumps({"_id": cid}), safe="")
        projection = quote(param, safe=",.")
        doc_list = self._get_json(
            f"/devices?query={query}&projection={projection}",
            timeout=timeout,
        )
        if not doc_list:
            return []
        flat = self._flatten_device_doc(doc_list[0])
        return [
            {"name": full_path, "writable": leaf.get("_writable", False)}
            for full_path, leaf in flat.items()
            if full_path.startswith(param)
        ]

    def ScheduleInform(
        self, CommandKey: str = "Test", DelaySeconds: int = 20, cpe_id=None
    ):
        """Schedule (or trigger) a CPE-to-ACS Inform.

        boardfarm parity: GenieACS has no scheduleInform task. For
        ``DelaySeconds == 0`` we POST any task with connection_request
        so the CPE immediately calls back (boardfarm uses a tiny GPV).
        For ``DelaySeconds > 0`` we SPV PeriodicInformTime to ``now +
        DelaySeconds`` so the next periodic Inform fires then.
        """
        cid = self._resolve_cpe_id(cpe_id)
        if DelaySeconds == 0:
            try:
                self._post_task(
                    cid,
                    {
                        "name": "getParameterValues",
                        "parameterNames": ["Device.DeviceInfo.SoftwareVersion"],
                    },
                    timeout=30,
                )
                success = True
                logger.info("Immediate connection request triggered for CPE %s", cid)
            except ConnectionError as exc:
                logger.error("Failed to trigger immediate connection: %s", exc)
                success = False
        else:
            target = datetime.now(timezone.utc) + timedelta(seconds=DelaySeconds)
            success = bool(
                self.SPV(
                    {
                        "Device.ManagementServer.PeriodicInformTime": target.strftime(
                            "%Y-%m-%dT%H:%M:%SZ"
                        )
                    },
                    cpe_id=cid,
                )
            )
        return [
            {
                "key": "ScheduleInform",
                "value": "1" if success else "0",
                "type": "boolean",
            }
        ]

    def GetRPCMethods(self, cpe_id=None):
        raise NotImplementedError(
            "GetRPCMethods: not implemented in the boardfarm reference"
        )

    def Download(
        self,
        url: str,
        filetype: str = "1 Firmware Upgrade Image",
        targetfilename: str = "",
        filesize: int = 200,
        username: str = "",
        password: str = "",
        commandkey: str = "",
        delayseconds: int = 10,
        successurl: str = "",
        failureurl: str = "",
        cpe_id=None,
    ):
        """Download RPC. Body shape ported from boardfarm Download (lines 379-437)."""
        cid = self._resolve_cpe_id(cpe_id)
        if not commandkey:
            commandkey = f"download-{int(time_now())}"
        extracted_filename = url.split("/")[-1].split("?")[0] if url else "firmware.img"
        body: dict[str, Any] = {
            "name": "download",
            "fileType": filetype,
            "url": url,
            "commandKey": commandkey,
            "delaySeconds": delayseconds,
            "fileName": extracted_filename,
        }
        if filesize > 0:
            body["fileSize"] = filesize
        if username:
            body["username"] = username
        if password:
            body["password"] = password

        resp = self._post_task(cid, body, timeout=300)
        logger.info("Download task created for CPE %s (commandKey=%s)", cid, commandkey)
        if isinstance(resp, list):
            return resp
        if isinstance(resp, dict):
            return [resp]
        return []

    def provision_cpe_via_tr069(self, tr069provision_api_list, cpe_id):
        """Iterate a [{rpc_name: [params]}, ...] list and dispatch each entry."""
        cid = self._resolve_cpe_id(cpe_id)
        for entry in tr069provision_api_list:
            for rpc_name, params_list in entry.items():
                method = getattr(self, rpc_name, None)
                if method is None:
                    raise AttributeError(f"unknown TR-069 RPC {rpc_name!r}")
                for param in params_list:
                    method(param, cpe_id=cid) if param else method(cpe_id=cid)

    # ------------------------------------------------------------------
    # ACS-side state (Task 12)
    # ------------------------------------------------------------------

    def list_cpes(self, criteria=None):
        """Return the list of CPE _id strings the ACS knows about.

        ``criteria`` is an optional GenieACS Mongo-style query dict
        (e.g. ``{"_lastInform": {"$gt": "2026-01-01"}}``); it's
        JSON-serialised and passed as the ``query`` URL parameter.
        """
        if criteria is not None:
            qs = urlencode({"query": json.dumps(criteria)})
            path = f"/devices?{qs}"
        else:
            path = "/devices"
        docs = self._get_json(path)
        return [doc["_id"] for doc in docs]

    def delete_cpe_record(self, cpe_id: str) -> bool:
        """DELETE /devices/{id}. Returns True on 200/204, False on 4xx."""
        url = urljoin(self._base_url, f"/devices/{quote(cpe_id)}")
        resp = self.client.delete(url, timeout=_DEFAULT_TIMEOUT)
        return resp.status_code in (200, 204)

    def get_cpe_connection_status(self, cpe_id: str) -> CpeConnectionStatus:
        """Build a CpeConnectionStatus from a GenieACS device record.

        Treats a CPE as ``online`` if its ``_lastInform`` is within the
        last 5 minutes (CWMP default periodic-inform interval is 300s,
        so a missed periodic Inform means the CPE is unreachable).
        """
        query = quote(json.dumps({"_id": cpe_id}), safe="")
        docs = self._get_json(f"/devices?query={query}")
        if not docs:
            return CpeConnectionStatus(online=False)
        doc = docs[0]

        def _parse_iso(raw):
            if not raw:
                return None
            # GenieACS emits "...Z" suffix; Python's fromisoformat handles
            # it directly on 3.11+ but we normalise to "+00:00" so older
            # interpreters work the same way.
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))

        last_inform = _parse_iso(doc.get("_lastInform"))
        last_boot = _parse_iso(doc.get("_lastBoot"))
        online = bool(
            last_inform
            and (datetime.now(timezone.utc) - last_inform).total_seconds() < 300
        )

        info = (doc.get("Device", {}) or {}).get("DeviceInfo", {}) or {}
        # _deviceId is GenieACS's stash of the Inform header fields
        # ({_Manufacturer, _OUI, _ProductClass, _SerialNumber}). Always
        # present even when individual Device.DeviceInfo.* leaves haven't
        # been GPV'd — useful for showing "who is this CPE" without
        # round-tripping the CPE.
        header = doc.get("_deviceId", {}) or {}

        def _leaf(name: str) -> str | None:
            leaf = info.get(name)
            if isinstance(leaf, dict):
                return leaf.get("_value")
            return None

        return CpeConnectionStatus(
            online=online,
            last_inform_time=last_inform,
            last_boot_time=last_boot,
            cached_manufacturer=_leaf("Manufacturer") or header.get("_Manufacturer"),
            cached_model=_leaf("ModelName") or header.get("_ProductClass"),
            cached_serial_number=_leaf("SerialNumber") or header.get("_SerialNumber"),
            cached_hardware_version=_leaf("HardwareVersion"),
            cached_software_version=_leaf("SoftwareVersion"),
        )


class HostPacketFilter:
    """Stub for the ACS host's iptables firewall. Task 13 fills bodies.

    AcsDevice requires ``packet_filter`` of type ``PacketFilter`` — we
    won't actually drive the ACS host's firewall in any UC, so methods
    raise NotImplementedError with a clear message rather than ship a
    fake-but-untested impl.
    """

    def __init__(self, device: Any) -> None:
        self._device = device

    def add_rule(self, chain, rule, position=None):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def remove_rule(self, chain, name):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def list_rules(self, chain):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def get_rule(self, chain, name):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def flush_chain(self, chain):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def set_default_policy(self, chain, policy):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def get_default_policy(self, chain):
        raise NotImplementedError("Task 13 — not exercised by any UC")

    def get_rule_counters(self, chain, name):
        raise NotImplementedError("Task 13 — not exercised by any UC")


class TcpdumpCapture:
    """Stub for tcpdump on the ACS host. Task 13 fills bodies."""

    def __init__(self, device: Any) -> None:
        self._device = device

    def start_tcpdump(
        self,
        interface,
        port=None,
        output_file="pkt_capture.pcap",
        filters=None,
        additional_filters="",
    ):
        raise NotImplementedError("Task 13")

    def stop_tcpdump(self, process_id):
        raise NotImplementedError("Task 13")

    def tshark_read_pcap(self, fname, additional_args=None, timeout=30, rm_pcap=False):
        raise NotImplementedError("Task 13")


class ScpFileTransfer:
    """Stub for SCP file transfer from the ACS host. Task 13 fills bodies."""

    def __init__(self, device: Any) -> None:
        self._device = device

    def delete_file(self, filename):
        raise NotImplementedError("Task 13")

    def scp_device_file_to_local(self, local_path, source_path):
        raise NotImplementedError("Task 13")
