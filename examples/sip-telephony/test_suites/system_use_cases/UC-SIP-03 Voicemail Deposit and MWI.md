# Use Case: Capture an Unanswered Call as Voicemail and Signal MWI

| Field | Value |
| --- | --- |
| ID | UC-SIP-03 |
| Status | Approved |
| Author(s) | |
| Date | 2026-05-12 |
| Test specifications | see [Traceability](#traceability) |

## Goal

When a callee fails to answer within the configured no-answer timeout,
divert the caller to the voicemail service so a message can be left,
and notify the callee of the new message via Message Waiting Indication
(MWI). Clearing the mailbox extinguishes the indicator.

## Scope

The E2E SIP telephony testbed — two registered SIP phones, the SIP
server (Kamailio + RTPEngine), and the voicemail sidecar acting as a
SIP application service. The mailbox owner is phone1; phone2 is the
caller leaving the message.

## Primary Actor

User (caller) controlling phone2, attempting to reach phone1.

## Stakeholders

| Stakeholder | Interest |
| --- | --- |
| User (caller) | Leave a message when the callee is unavailable |
| User (callee, mailbox owner) | Be reliably notified of new messages; reach them via MWI |
| SIP Server Administrator | No-answer routing and MWI subscriptions stay consistent across the server and the sidecar |
| Voicemail Sidecar | Receive routed calls, store deposits, expose mailbox state |
| Network Operations | No orphan dialogs after deposit; MWI state matches mailbox state |

## Level

User-goal

## Preconditions

1. The SIP server is running and operational.
2. The voicemail sidecar is running and registered with the SIP server
   as the voicemail application UA.
3. Both phones are powered on, network-reachable, and registered.
4. phone1 has voicemail enabled on the server (no-answer call routing
   targets the voicemail sidecar).
5. phone1's mailbox starts with no pending (unheard) messages.

## Minimal Guarantees

- If the deposit fails, the SIP server tears down the dialog cleanly so
  no orphan call state remains.
- MWI state is never set without a corresponding stored message.
- After mailbox clearing, MWI is reset to inactive even if intermediate
  failures occurred earlier in the flow.

## Success Guarantees

1. A no-answer scenario routes the caller to the voicemail sidecar,
   which plays the greeting.
2. After the caller leaves a message, phone1's mailbox contains exactly
   one unheard message.
3. phone1's MWI indicator is active and reflects the mailbox state.
4. When the mailbox is cleared, MWI transitions to inactive.

## Trigger

phone2 dials phone1, and phone1 does not answer within the no-answer
timeout configured on the SIP server.

## Main Success Scenario

1. phone2 dials phone1's number; the SIP server routes the INVITE to
   phone1's registered contact.
2. phone1 rings but does not answer; the server's no-answer timer for
   phone1 expires.
3. The SIP server reroutes the call to the voicemail sidecar (typically
   via a `302 Moved Temporarily` or server-side fork to the voicemail
   address-of-record).
4. The sidecar accepts the call and plays phone1's voicemail greeting
   to phone2.
5. phone2 leaves a voicemail message; the sidecar records the audio
   into phone1's mailbox.
6. The sidecar terminates the call with BYE; phone2 returns to idle.
7. The sidecar notifies the server that phone1's mailbox state has
   changed (one unheard message).
8. The SIP server sends a `NOTIFY` with `Event: message-summary` to
   phone1's active MWI subscription, indicating 1 new message.
9. phone1 activates its MWI indicator.
10. Later, the mailbox is cleared (administratively or by phone1
    listening to and deleting the message).
11. The sidecar publishes the updated mailbox state; the server NOTIFYs
    phone1 with zero new messages.
12. phone1 deactivates its MWI indicator.

## Extensions

- **2a. phone1 declines the call before timeout.**
  1. phone1 responds with `486 Busy Here` or `603 Decline`.
  2. The SIP server routes to voicemail per busy/decline policy
     (if enabled) or returns the response to phone2.
  3. If voicemail handles the call, continue from step 4; otherwise the
     use case ends without a deposit and MWI is not changed.

- **3a. Voicemail sidecar is unreachable.**
  1. The server's redirect or fork to the voicemail UA fails.
  2. The server returns a `480 Temporarily Unavailable` (or similar)
     to phone2; phone2 hangs up.
  3. Use case fails. Mailbox and MWI state are unchanged. Minimal
     guarantees are met.

- **5a. Caller hangs up before recording.**
  1. phone2 ends the call during the greeting or before speaking.
  2. The sidecar discards the partial recording; no message is stored.
  3. Mailbox and MWI state are unchanged. Minimal guarantees are met.

- **8a. MWI subscription is absent or expired.**
  1. The server has no active subscription for phone1's mailbox.
  2. The mailbox is updated but no NOTIFY is sent; phone1's indicator
     remains unchanged until a fresh subscription is established.
  3. Minimal guarantees are met; success guarantee #3 is deferred until
     phone1 re-subscribes.

## Technology and Data Variations

| Step | Variation | Impact |
| --- | --- | --- |
| 3 | Voicemail routing: `302` redirect vs server-side fork | Both flows reach the sidecar; trace differs on the wire but the use case outcome is identical |
| 8 | MWI subscription model: solicited (`SUBSCRIBE`) vs unsolicited NOTIFY | Solicited requires phone1 to have an active subscription; unsolicited NOTIFY can be sent to any registered contact |
| 5 | Recording codec: G.711 (μ-law/a-law) vs Opus | Storage format and bandwidth vary; functional outcome unchanged |
| 1 | SIP transport: UDP / TCP / TLS | Routing and MWI traverse the same transport as registration |
| 10 | Mailbox-clear trigger: phone1 listens-then-deletes vs sidecar admin clear | Both reach step 11; the test uses sidecar admin clear for determinism |

## Traceability

| Artifact | pytest-bdd | Robot Framework |
| --- | --- | --- |
| Test specification | `test_suites/pytest_fw/features/UC-SIP-03 Voicemail Deposit and MWI.feature` | *planned* |
| Step / keyword impl | `test_suites/pytest_fw/step_defs/sip_phone_steps.py` | *planned* |
| Business-logic / delegation | `testprotocols: packages/testoperations/src/testoperations/sip_phone.py` | *planned* |

## Related Information

- Voicemail signalling for SIP is specified by [RFC 3842 — A Message
  Summary and Message Waiting Indication Event Package for SIP](https://www.rfc-editor.org/rfc/rfc3842).
- Call forwarding patterns (no-answer redirect) follow standard SIP
  routing in Kamailio; the voicemail sidecar is registered as the
  target AOR for phone1's no-answer route.
- Predecessor use case: [UC-SIP-01 User Makes a One-Way Call](UC-SIP-01%20User%20Makes%20a%20One-Way%20Call.md)
  covers the answered-call path that this use case branches from when
  the callee does not pick up.
- Phone numbers registered on the SIP server: 1000 (phone1, mailbox
  owner), 2000 (phone2, caller).
