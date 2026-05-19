Feature: UC-CPE-FW-03 LAN egress block

  As a CPE admin
  I want to block a LAN client's egress to a specific WAN destination
  So that targeted policy is enforceable from the configuration channel

  Background:
    Given the CPE is in its factory-default firewall state
    And the following devices are required for this use case:
      | role         | network_location |
      | wan_blocked  | WAN              |
      | wan_other    | WAN              |
      | lan_host     | LAN              |
    And the wan_blocked runs an HTTP service on port 80
    And the wan_other runs an HTTP service on port 80
    And the lan_host can reach the wan_blocked and the wan_other

  Scenario: UC-CPE-FW-03-Main: egress block is enforced and observable
    When the admin adds an egress deny rule for the lan_host to the wan_blocked
    Then the rule is observable on the CPE
    And the lan_host cannot reach the wan_blocked
    And the lan_host can still reach the wan_other
    When the admin removes the egress deny rule
    Then the lan_host can reach the wan_blocked again
