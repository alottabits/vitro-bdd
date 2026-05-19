Feature: UC-CPE-FW-01 Default WAN-LAN deny posture

  As a CPE deployment baseline
  I want WAN-originated probes to LAN to be denied without any operator rules
  So that LAN hosts are isolated by default while LAN-originated egress works

  Background:
    Given the CPE is in its factory-default firewall state
    And the following devices are required for this use case:
      | role        | network_location |
      | wan_server  | WAN              |
      | wan_client  | WAN              |
      | lan_host    | LAN              |
    And the lan_host runs an HTTP service on port 80

  Scenario: UC-CPE-FW-01-Main: WAN cannot reach LAN HTTP; LAN can reach WAN
    When the wan_client probes the CPE's WAN IP on port 80
    Then the CPE denies the connection
    When the lan_host issues an HTTP GET to the wan_server
    Then the wan_server returns 200 OK
