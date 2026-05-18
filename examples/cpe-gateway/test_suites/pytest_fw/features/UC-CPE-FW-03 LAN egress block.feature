Feature: UC-CPE-FW-03 LAN egress block

  As a CPE admin
  I want to block a LAN client's egress to a specific WAN destination
  So that targeted policy is enforceable from the configuration channel

  Background:
    Given the CPE is in its factory-default firewall state
    And the LAN host has connectivity to two WAN destinations: "wan_blocked" and "wan_other"

  Scenario: UC-CPE-FW-03-Main: egress block is enforced and observable
    When the admin adds an egress deny rule for the LAN host to "wan_blocked"
    Then the rule is observable on the CPE
    And the LAN host cannot reach "wan_blocked"
    And the LAN host can still reach "wan_other"
    When the admin removes the egress deny rule
    Then the LAN host can reach "wan_blocked" again
