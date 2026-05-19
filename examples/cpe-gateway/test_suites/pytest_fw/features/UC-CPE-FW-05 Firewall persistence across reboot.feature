Feature: UC-CPE-FW-05 Firewall persistence across reboot

  As a CPE operator
  I want operator-added firewall rules to survive a reboot
  So that policy doesn't silently revert after maintenance windows or remote restarts

  Background:
    Given the CPE is in its factory-default firewall state
    And the following devices are required for this use case:
      | role        | network_location |
      | wan_client  | WAN              |
      | lan_host    | LAN              |
    And the lan_host runs an HTTP service on port 80

  Scenario: UC-CPE-FW-05-Main: console reboot preserves operator-added rules
    When the operator adds a port forward "lan_http" from WAN port 80 to the lan_host on port 80
    Then the wan_client can reach the lan_host service on the CPE's WAN IP
    When the operator reboots the CPE via the console
    Then the CPE returns to service within 120 seconds
    And the rule is observable on the CPE
    And the wan_client can still reach the lan_host service on the CPE's WAN IP
