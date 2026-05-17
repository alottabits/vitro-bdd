Feature: UC-SIP-02 Call Hold and Resume

  As a user
  I want to place an active call on hold and resume it later
  So that I can attend to other matters without terminating the call

  Background:
    Given the SIP server is running
    And there are at least 2 SIP phones registered

  Scenario: UC-SIP-02-Main-H1 — caller places callee on hold and resumes
    When phone1 dials phone2
    And phone2 answers the incoming call
    Then both phones should be connected
    When phone1 places the call on hold
    Then phone1 is in hold state
    And phone2 indicates hold (media inactive)
    When phone1 resumes the held call
    Then phone1 is connected
    And the sip server has exactly 1 active dialog
    When phone1 hangs up
    Then both phones return to idle
    And the sip server has 0 active dialogs
