Feature: UC-CPE-FW-01 Default WAN-LAN deny posture

  As a CPE deployment baseline
  I want WAN-originated probes to LAN to be denied without any operator rules
  So that LAN hosts are isolated by default while LAN-originated egress works

  Background:
    Given the CPE is in its factory-default firewall state
    And a LAN host runs an HTTP service on port 80

  Scenario: UC-CPE-FW-01-Main: WAN cannot reach LAN HTTP; LAN can reach WAN
    When a WAN client probes the CPE's WAN IP on port 80
    Then the probe times out
    When the LAN host issues an HTTP GET to a WAN server
    Then the WAN server returns 200 OK
