# Must Fix — Remaining Items

Tech-debt and follow-up items for the sip-telephony example. None are
blocking; BDD scenarios are fully green.

## 1. Step-def `mypy --strict` is not clean

`mypy test_suites/pytest_fw/step_defs/` is **clean under default mypy**
(0 errors). Under `--strict` it produces ~71 errors, all
`[no-untyped-def]` style — step functions accept `bf_context`,
`device_manager`, `vitro_config`, etc. without type annotations.

The same pattern was tightened in
`sdwan-digital-twin/test_suites/pytest_fw/step_defs/sdwan_steps.py` and
that file is now `--strict` clean. The same broad annotation pass on
`sip_phone_steps.py` would close this gap.

**Decision to make:** is `--strict` cleanliness a goal for
sip-telephony's test code? If yes, schedule the annotation pass — same
shape as the sdwan_steps.py pass, ~150 step functions to touch.

## 2. `verify_rtp_session(phone: Any)` uses raw pexpect

The function is currently dormant test code; it accesses
`phone.sendline(...)`, `phone.expect(...)`, `phone.before`,
`phone.prompt` — these are pexpect-console attrs (on
`_console: VitroPexpect`), not on the device's capability surface. Typed
as `Any` for now.

**Decision to make:** when this function gets revived (or its
replacement is written), refactor away from raw pexpect into
capability-method calls. SIP message verification belongs on
`SipServer.get_recent_messages()` or similar, not on the phone driver's
pexpect console.

## 3. Deferred type-tightening in `testoperations/sip_phone.py`

Two `Any`-typed params remain (in `pcap_capture.tcpdump` and
`iperf_client.start_iperf`). Both are operation/protocol contract drift
to clean up when the respective capability surfaces stabilise.
