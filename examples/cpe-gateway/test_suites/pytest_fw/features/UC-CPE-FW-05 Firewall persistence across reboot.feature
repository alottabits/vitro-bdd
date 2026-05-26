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
      | lan_server  | LAN              |

  Scenario: UC-CPE-FW-05-Main: reboot preserves operator-added rules
    When the operator adds a port forward "lan_http" from WAN port 80 to the lan_server on port 80
    And the wan_client issues an HTTP GET to the lan_server via the CPE's WAN IP on port 80
    Then the lan_server is reachable
    When the lan_server issues an HTTP GET to the wan_server
    Then the wan_server is reachable
    When the operator reboots the CPE
    Then the CPE returns to service within 120 seconds
    And the lan_server recovers its LAN network connectivity within 30 seconds
    When the wan_client issues an HTTP GET to the lan_server via the CPE's WAN IP on port 80
    Then the lan_server is reachable
    When the lan_server issues an HTTP GET to the wan_server
    Then the wan_server is reachable
