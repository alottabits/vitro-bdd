Feature: UC-SIP-03 Voicemail Deposit and MWI

  As a user
  I want unanswered calls to be captured as voicemail messages
  So that I can review them later via MWI-driven mailbox access

  Background:
    Given the SIP server is running
    And the voicemail sidecar is running and registered
    And there are at least 2 SIP phones registered
    And phone1 has voicemail enabled on the server
    And phone1 has no pending voicemail messages

  Scenario: UC-SIP-03-Main-V1 — no-answer goes to voicemail and raises MWI
    When phone2 dials phone1
    And phone1 does not answer within the no-answer timeout
    Then the sip server reroutes the call to voicemail
    And phone2 hears the voicemail greeting
    When phone2 leaves a voicemail message
    Then phone1's mailbox has 1 unheard message
    And phone1's MWI indicator is active

  Scenario: UC-SIP-03-Clear-V1 — clearing voicemail clears MWI
    Given phone1 has 1 unheard voicemail message
    When the sip server clears phone1's voicemail
    Then phone1's MWI indicator is inactive
