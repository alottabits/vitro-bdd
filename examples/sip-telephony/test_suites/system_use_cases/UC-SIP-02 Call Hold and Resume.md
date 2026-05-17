# Use Case: Place a Call on Hold and Resume It

| Field | Value |
| --- | --- |
| ID | UC-SIP-02 |
| Status | Approved |
| Author(s) | |
| Date | 2026-05-12 |
| Test specifications | see [Traceability](#traceability) |

## Goal

Allow a user in an established voice call to suspend the audio stream
(place the remote party on hold) and later restore it, without tearing
down the SIP dialog.

## Scope

The E2E SIP telephony testbed — two registered SIP phones and the SIP
server (Kamailio + RTPEngine) on a single segment. The voicemail
sidecar is out of scope for this use case.

## Primary Actor

User (caller) controlling phone1, the party initiating the hold.

## Stakeholders

| Stakeholder | Interest |
| --- | --- |
| User (caller) | Pause the conversation without dropping the call |
| User (callee) | Receive a clear hold indication and resume without artefacts |
| SIP Server Administrator | Hold/resume must not leak dialog state or media resources |
| RTPEngine | Honour the media re-negotiation; release/restore relay slots cleanly |
| Network Operations | No stuck dialogs, no orphan RTP streams after resume or hang-up |

## Level

User-goal

## Preconditions

1. The SIP server is running and operational.
2. Both phones are powered on, have network connectivity, and are
   registered with the SIP server.
3. The caller knows the callee's phone number.

## Minimal Guarantees

- Hold and resume requests that the server cannot honour leave the
  active dialog intact.
- A failed resume does not strand the dialog: either resume completes
  cleanly or the call can be terminated normally.
- After the call ends, the server reports zero active dialogs for the
  participating phones, regardless of whether hold/resume succeeded.

## Success Guarantees

1. After hold, phone1 reports the call in hold state and phone2 reports
   a hold indication (media inactive in the receive direction).
2. The SIP dialog established for the original call remains in place
   throughout hold and resume (no second dialog is created).
3. After resume, both phones are connected with bidirectional media,
   and the SIP server reports exactly one active dialog for the pair.
4. After hang-up, both phones return to idle and the SIP server reports
   zero active dialogs.

## Trigger

A user with an active, connected call presses the **Hold** control on
their phone.

## Main Success Scenario

1. phone1 dials phone2's number and the SIP server routes the INVITE.
2. phone2 answers; the SIP handshake completes and RTP media is
   established in both directions.
3. phone1 invokes Hold. The phone sends a re-INVITE with the SDP
   stream direction attribute set to `sendonly` (or `inactive`).
4. The SIP server forwards the re-INVITE to phone2.
5. phone2 acknowledges the media re-negotiation with `200 OK` and the
   corresponding `recvonly` (or `inactive`) SDP.
6. phone1 sends ACK; RTPEngine pauses the affected media direction.
7. phone1 displays the call as held; phone2 surfaces a hold indication.
8. The original SIP dialog remains the only active dialog on the server.
9. phone1 invokes Resume. The phone sends a re-INVITE with the SDP
   stream direction restored to `sendrecv`.
10. The SIP server forwards the re-INVITE to phone2; phone2 answers
    `200 OK` with `sendrecv`.
11. phone1 sends ACK; RTPEngine restores bidirectional media.
12. Both phones display the call as connected; the server still reports
    exactly one active dialog.
13. phone1 hangs up; a BYE traverses the server and is acknowledged by
    phone2.
14. Both phones return to idle and the server reports zero active
    dialogs.

## Extensions

- **3a. Hold re-INVITE rejected by callee.**
  1. phone2 responds with a `4xx`/`5xx` to the hold re-INVITE.
  2. phone1 surfaces the rejection; the call remains connected.
  3. The use case continues from step 13 (caller may hang up) or
     retries from step 3.

- **5a. Hold timer expires without `200 OK`.**
  1. phone1's transaction layer times out the re-INVITE.
  2. phone1 keeps the original dialog and clears its local hold state.
  3. Minimal guarantees are met; the use case may retry from step 3.

- **9a. Resume re-INVITE rejected by callee.**
  1. phone2 responds with a `4xx`/`5xx` to the resume re-INVITE.
  2. phone1 keeps the call in hold state and surfaces an error.
  3. The use case may retry resume (step 9) or terminate via step 13.

- **11a. RTPEngine fails to restore media.**
  1. SIP signalling resumes but no audio is observed by either party.
  2. Either party hangs up; flow continues from step 13.
  3. Use case fails. Minimal guarantees are met.

## Technology and Data Variations

| Step | Variation | Impact |
| --- | --- | --- |
| 3 | Hold semantics: `a=sendonly` vs `a=inactive` | Determines whether phone2 may still transmit media while held; `inactive` mutes both directions |
| 3, 9 | Music-on-hold (MoH) source | If a MoH server is wired in, phone2 hears music in place of silence; out of scope for this UC variant |
| 1 | SIP transport: UDP / TCP / TLS | Re-INVITE traverses the same transport as the original INVITE |
| 2 | Codec: G.711 / G.729 / Opus | Codec is preserved across hold and resume unless the re-INVITE renegotiates it |
| — | IP version: IPv4 / IPv6 / dual-stack | Hold/resume signalling is transport-agnostic at this layer |

## Traceability

| Artifact | pytest-bdd | Robot Framework |
| --- | --- | --- |
| Test specification | `test_suites/pytest_fw/features/UC-SIP-02 Call Hold and Resume.feature` | *planned* |
| Step / keyword impl | `test_suites/pytest_fw/step_defs/sip_phone_steps.py` | *planned* |
| Business-logic / delegation | `testprotocols: packages/testoperations/src/testoperations/sip_phone.py` | *planned* |

## Related Information

- Hold/resume in SIP is specified by [RFC 3264](https://www.rfc-editor.org/rfc/rfc3264)
  — offer/answer with SDP stream direction attributes.
- Predecessor use case: [UC-SIP-01 User Makes a One-Way Call](UC-SIP-01%20User%20Makes%20a%20One-Way%20Call.md)
  establishes the call that hold/resume operates on.
- Successor use case: [UC-SIP-03 Voicemail Deposit and MWI](UC-SIP-03%20Voicemail%20Deposit%20and%20MWI.md)
  covers unanswered-call handling, complementary to mid-call hold.
- Phone numbers registered on the SIP server: 1000 (phone1), 2000 (phone2).
