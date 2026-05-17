Feature: UC-SIP-01 User Makes a One-Way Call

  As a user
  I want to make a voice call from one SIP phone to another
  So that I can establish voice communication

  Background:
    Given the SIP server is running and operational
    And the following phones are required for this use case:
      | phone_name |
      | phone1     |
      | phone2     |
      | phone3     |

  # Main Success Scenario — Caller/Callee Permutations
  # All three phones share one segment; there is no NAT. The six variations
  # exercise the SIP proxy's routing in every direction across the three phones.

  Scenario: UC-SIP-01-Main-V1: phone1 calls phone2
    Given "phone1" with number "1000" is registered
    And "phone2" with number "2000" is registered
    And "phone1" is the caller and "phone2" is the callee
    When the caller calls the callee
    Then the callee phone should start ringing
    When the callee answers the call
    Then both phones should be connected
    And a bidirectional RTP media session should be established
    When the caller hangs up
    Then the SIP server should terminate the call
    And both phones should return to idle state

  Scenario: UC-SIP-01-Main-V2: phone1 calls phone3
    Given "phone1" with number "1000" is registered
    And "phone3" with number "3000" is registered
    And "phone1" is the caller and "phone3" is the callee
    When the caller calls the callee
    Then the callee phone should start ringing
    When the callee answers the call
    Then both phones should be connected
    And a bidirectional RTP media session should be established
    When the caller hangs up
    Then the SIP server should terminate the call
    And both phones should return to idle state

  Scenario: UC-SIP-01-Main-V3: phone2 calls phone1
    Given "phone2" with number "2000" is registered
    And "phone1" with number "1000" is registered
    And "phone2" is the caller and "phone1" is the callee
    When the caller calls the callee
    Then the callee phone should start ringing
    When the callee answers the call
    Then both phones should be connected
    And a bidirectional RTP media session should be established
    When the caller hangs up
    Then the SIP server should terminate the call
    And both phones should return to idle state

  Scenario: UC-SIP-01-Main-V4: phone2 calls phone3
    Given "phone2" with number "2000" is registered
    And "phone3" with number "3000" is registered
    And "phone2" is the caller and "phone3" is the callee
    When the caller calls the callee
    Then the callee phone should start ringing
    When the callee answers the call
    Then both phones should be connected
    And a bidirectional RTP media session should be established
    When the caller hangs up
    Then the SIP server should terminate the call
    And both phones should return to idle state

  Scenario: UC-SIP-01-Main-V5: phone3 calls phone1
    Given "phone3" with number "3000" is registered
    And "phone1" with number "1000" is registered
    And "phone3" is the caller and "phone1" is the callee
    When the caller calls the callee
    Then the callee phone should start ringing
    When the callee answers the call
    Then both phones should be connected
    And a bidirectional RTP media session should be established
    When the caller hangs up
    Then the SIP server should terminate the call
    And both phones should return to idle state

  Scenario: UC-SIP-01-Main-V6: phone3 calls phone2
    Given "phone3" with number "3000" is registered
    And "phone2" with number "2000" is registered
    And "phone3" is the caller and "phone2" is the callee
    When the caller calls the callee
    Then the callee phone should start ringing
    When the callee answers the call
    Then both phones should be connected
    And a bidirectional RTP media session should be established
    When the caller hangs up
    Then the SIP server should terminate the call
    And both phones should return to idle state

  # Extension Scenarios — Error Handling (routing-independent)
  # These scenarios test error conditions that behave the same regardless of caller/callee pair.

  Scenario: UC-SIP-01-3.a: Invalid Phone Number
    Given "phone2" is the caller and "phone3" is the callee
    And the caller phone is idle
    When the caller takes the phone off-hook
    And the caller dials an unregistered phone number
    Then the SIP server should send a "404 Not Found" response
    And the caller phone should play busy tone or error message
    When the caller hangs up
    Then the caller phone should return to idle state

  Scenario: UC-SIP-01-8.a: Callee is Busy
    Given "phone2" is the caller and "phone3" is the callee
    And the caller phone is idle
    And the callee phone is in an active call
    When the caller takes the phone off-hook
    And the caller dials the callee's number
    Then the callee phone should send a "486 Busy Here" response
    And the caller phone should play busy tone
    When the caller hangs up
    Then the caller phone should return to idle state

  Scenario: UC-SIP-01-11.a: Callee Does Not Answer (Timeout)
    Given "phone2" is the caller and "phone3" is the callee
    And the caller phone is idle
    And the callee phone is idle
    When the caller takes the phone off-hook
    And the caller dials the callee's number
    Then the callee phone should start ringing
    When the callee does not answer within the timeout period
    Then the SIP server should send a timeout response
    And the caller phone should stop ringing indication
    When the caller hangs up
    Then the caller phone should return to idle state

  Scenario: UC-SIP-01-11.b: Callee Rejects the Call
    Given "phone2" is the caller and "phone3" is the callee
    And the caller phone is idle
    And the callee phone is idle
    When the caller takes the phone off-hook
    And the caller dials the callee's number
    Then the callee phone should start ringing
    When the callee rejects the call
    Then the SIP server should send a rejection response
    And the caller phone should play busy tone or rejection message
    When the caller hangs up
    Then the caller phone should return to idle state

  Scenario: UC-SIP-01-15.a: RTP Media Fails to Establish
    Given "phone2" is the caller and "phone3" is the callee
    And the caller phone is idle
    And the callee phone is idle
    When the caller takes the phone off-hook
    And the caller dials the callee's number
    And the callee answers the call
    Then the SIP signaling should complete successfully
    But the RTP media path should fail to establish
    And one or both parties should experience no audio
    When either party hangs up due to communication failure
    Then the SIP server should terminate the call
    And both phones should return to idle state
