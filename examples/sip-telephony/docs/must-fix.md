# Must Fix: Structural Satisfaction Deficit (Registration Gate Crash)

According to the new architecture, the `device_manager` enforces the full shape of the device archetype at registration via `isinstance(driver, DeviceProtocol)`.

If we look at `testprotocols/packages/testprotocols/src/testprotocols/devices/voice.py`:
*   `SipPhoneDevice` (the archetype for `"linux_sip_phone"`) **requires**:
    *   `sip_phone: SipPhone`
    *   `ip_interface: IpInterface`
    *   `dhcp_client: DhcpClient`
*   `SipServerDevice` (the archetype for `"linux_sip_server"`) **requires**:
    *   `sip_server: SipServer`
    *   `pcap: PcapCapture`
    *   `file_transfer: FileTransfer`

## The Issue
In `PjsuaPhone.__init__`, the code only assigns `self.sip_phone = self._SipPhoneImpl(self)`. 
In `KamailioSipServer.__init__`, the code only assigns `self.sip_server = self._SipServerImpl(self)`. 
Because they are missing their sibling capabilities, `isinstance(driver, SipPhoneDevice)` and `isinstance(driver, SipServerDevice)` will evaluate to `False`, and Palco's device manager will reject them at boot.

## The Fix
Provide the missing capabilities. Because both drivers inherit from `LinuxDevice` (which already implements `start_tcpdump`, `delete_file`, `release_dhcp`, etc.), these can be easily wrapped in inner classes:

### For `KamailioSipServer`:
```python
class KamailioSipServer(LinuxDevice):
    def __init__(self, config: dict, cmdline_args: Namespace) -> None:
        # ... existing init ...
        self.sip_server = self._SipServerImpl(self)
        self.pcap = self._PcapCaptureImpl(self)
        self.file_transfer = self._FileTransferImpl(self)

    class _PcapCaptureImpl:
        def __init__(self, device): self._device = device
        def start_tcpdump(self, *args, **kwargs): return self._device.start_tcpdump(*args, **kwargs)
        def stop_tcpdump(self, process_id): return self._device.stop_tcpdump(process_id)
        def tshark_read_pcap(self, *args, **kwargs): return self._device.tshark_read_pcap(*args, **kwargs)

    class _FileTransferImpl:
        def __init__(self, device): self._device = device
        def delete_file(self, filename): return self._device.delete_file(filename)
        def scp_device_file_to_local(self, local_path, source_path): return self._device.scp_device_file_to_local(local_path, source_path)
```

### For `PjsuaPhone`:
Add `self.dhcp_client = _DhcpClientImpl(self)` and `self.ip_interface = _IpInterfaceImpl(self)`. 
*(Note: `LinuxDevice` natively has most `IpInterface` methods, but it is currently missing `get_interface_mtu_size`, `enable_ipv6`, and `disable_ipv6`. Your inner wrapper can implement these by shelling out to `ifconfig`/`sysctl`, or raise `NotImplementedError` if Pjsua doesn't need them.)*

---

## Status — 2026-05-02

### Addressed during the protocol decoupling migration

> **Heads-up on the original framing:** The opening claim that `device_manager`
> rejects drivers at *boot/registration* via `isinstance(driver, DeviceProtocol)`
> turned out to be incorrect — palco's `device_manager.register_device` does
> NOT do an isinstance check; it just calls `pluggy.register`. The `isinstance`
> gate runs at *retrieval* time inside `get_device_by_type` /
> `get_devices_by_type`. The deficits flagged here therefore did not break
> boot, but they DO break (and did break) Protocol-typed lookups once tests
> stopped importing concrete drivers — see commit `53c5b6c` for the step-def
> refactor that exposed this. All structural-satisfaction fixes still landed
> (and were necessary for the architectural payoff to be real).

The original 4 deficits and their resolutions:

| Item | Resolution | Commit |
|---|---|---|
| `PjsuaPhone` missing `ip_interface`, `dhcp_client` | Added inner-class wrappers delegating to `LinuxDevice` (with shell-out for `get_interface_mtu_size` / `enable_ipv6` / `disable_ipv6`) | `b76ba2f` |
| `KamailioSipServer` missing `pcap`, `file_transfer` | Added inner-class wrappers delegating to `LinuxDevice` | `b76ba2f` |
| `PjsuaPhone._sipserver_fqdn` set dynamically but never declared on the class | Initialised in `__init__` with the legacy default | `b76ba2f` |
| Step defs imported concrete drivers | Refactored to `device_manager.get_device_by_type(SipPhoneDevice / SipServerDevice)` | `53c5b6c` |

Smoke confirms `isinstance(phone, SipPhoneDevice)` and `isinstance(server, SipServerDevice)` both return True. 14/14 BDD scenarios pass on the new stack.

---

### Remaining — for review and decision

These are tech-debt items surfaced by the structural-satisfaction work. None are blocking; sip-telephony BDD is fully green.

#### 1. ~~`_PhoneFixture(SipPhoneDevice, Protocol)` workaround in step defs~~ — RESOLVED 2026-05-04

Decision taken: **path (a)**. `_PhoneFixture` has been deleted and the
attributes it carried have been redistributed:

| Attribute | Resolution |
|---|---|
| `number: str` | Promoted to the `SipPhoneDevice` archetype (`testprotocols/devices/voice.py`) — intrinsic to "I am a SIP phone" regardless of substrate. |
| `name: str` | Dropped. Step defs now read `phone.device_name` (inherited from `PalcoDevice`). The `name` `@property` alias on `PjsuaPhone` was deleted. |
| `phone_started: bool` | Dropped from the test surface. The off-hook step now relies solely on `phone.sip_phone.is_idle()` (which is False if pjsua never started, so the started-vs-not check is folded into the readiness assertion). The flag remains driver-private for `PjsuaPhone.close()` lifecycle bookkeeping. |

Additionally, a framework-neutral `BaseDeviceProtocol` was introduced in
`testprotocols/devices/base.py` carrying the universal identity pair
(`device_name: str` and `device_type: str`). All 13 device archetypes
inherit from it, so step defs typed against any archetype can read
identity attributes for log / assertion messages without needing a
plugin-local Protocol extension. Framework-specific identity (palco's
`config: DeviceConfigType`, `get_interactive_consoles()` returning
`PalcoPexpect`, …) deliberately stays out of testprotocols — when a
testbed plugin's step defs need framework-specific surface beyond the
archetype, the pattern is to declare a per-testbed combined Protocol
(e.g. `SipPhoneFixture(SipPhoneDevice, PalcoDeviceBase, Protocol)`)
in the plugin itself, not in testprotocols and not in palco core.

Knock-on cleanup, also landed:

- `testoperations/sip_phone.py::call_a_phone` now takes `callee: SipPhoneDevice`
  (was `callee: Any`) — resolves item #5's cross-reference for free.

Verification: 134/134 unit tests pass; `mypy test_suites/pytest_fw/step_defs/`
clean; `mypy testprotocols/ testoperations/` clean; runtime
`isinstance(phone, SipPhoneDevice)` still True for `PjsuaPhone`.

#### 2. Step-def `mypy --strict` is not clean

`mypy test_suites/pytest_fw/step_defs/` is **clean under default mypy** (0 errors). Under `--strict` it produces ~71 errors, all `[no-untyped-def]` style — step functions accept `bf_context`, `device_manager`, `palco_config`, etc. without type annotations.

The same pattern was tightened in `sdwan-digital-twin/test_suites/pytest_fw/step_defs/sdwan_steps.py` (commit `183736d`) and `sdwan_steps.py` is now `--strict` clean. The same broad annotation pass on `sip_phone_steps.py` would close this gap.

**Decision to make:** is `--strict` cleanliness a goal for sip-telephony's test code? If yes, schedule the annotation pass — same shape as the sdwan_steps.py pass, ~150 step functions to touch.

#### 3. `verify_rtp_session(phone: Any)` uses raw pexpect

The function is currently dormant test code; it accesses `phone.sendline(...)`, `phone.expect(...)`, `phone.before`, `phone.prompt` — these are pexpect-console attrs (on `_console: PalcoPexpect`), not on `LinuxDevice` itself. Typed as `Any` for now.

**Decision to make:** when this function gets revived (or its replacement is written), refactor away from raw pexpect into capability-method calls. SIP message verification belongs on `SipServer.get_recent_messages()` or similar, not on the phone driver's pexpect console.

#### 4. ~~(Open architectural question) Where does `number` live — `SipPhone` capability or `SipPhoneDevice` archetype?~~ — RESOLVED 2026-05-04

Decision taken: **`SipPhoneDevice` archetype owns `number`**. The device IS
the SIP-phone-with-a-number; the `SipPhone` capability remains the
behavioural surface (dial / answer / hold). Number-as-identity is
device-level.

Rationale for choosing the device interpretation over the capability one:

- The number is a per-fixture *identity* attribute (set from config, used to
  address the device), not a *behaviour* the substrate can implement.
- A non-device "SipPhone capability" mock that needs to carry a number can
  either (a) wrap it in a `SipPhoneDevice`-shaped object, or (b) live in
  test scaffolding that doesn't go through `device_manager`. Both are valid.
- The test layer was *already* reaching for `phone.number` on the device
  surface, and operations that take SIP phones receive devices, not bare
  capability objects.

#### 5. Deferred type-tightening in `testoperations/sip_phone.py`

Two `Any`-typed params remain (in `pcap_capture.tcpdump` and
`iperf_client.start_iperf`), flagged during the migration's type-tightening
pass (commit `8563e88` in `testprotocols`). Both are operation/protocol
contract drift between the source palco-templates and palco-operations.

The third `Any` flagged in the original list — `call_a_phone(callee: Any)` —
was tightened to `callee: SipPhoneDevice` as part of the item #1 / #4
resolution above.
