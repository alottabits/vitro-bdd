Feature: UC-CPE-FW-05 Firewall persistence across reboot

  As a CPE operator
  I want operator-added firewall rules to survive a reboot
  So that policy doesn't silently revert after maintenance windows or remote restarts

  Background:
    Given the CPE is in its factory-default firewall state
    And the following devices are required for this use case:
      | role        | network_location |
      | wan_server  | WAN              |
      | wan_client  | WAN              |
      | lan_server    | LAN              |
    And the lan_server runs an HTTP service on port 80
    And the wan_server runs an HTTP service on port 80

  Scenario: UC-CPE-FW-05-Main: reboot preserves operator-added rules
    When the operator adds a port forward "lan_http" from WAN port 80 to the lan_server on port 80
    Then the wan_client can reach the lan_server service on the CPE's WAN IP
    And the lan_server can issue an HTTP GET to the wan_server
    When the operator reboots the CPE
    Then the CPE returns to service within 120 seconds
    And the wan_client can still reach the lan_server service on the CPE's WAN IP
    And the lan_server can still issue an HTTP GET to the wan_server
