Feature: UC-CPE-FW-02 Inbound port forward

  As a CPE operator
  I want to open a port forward from WAN to a LAN host
  So that an external client can reach the LAN service via the CPE's WAN IP

  Background:
    Given the CPE is in its factory-default firewall state
    And a LAN host runs an HTTP service on port 80

  Scenario: UC-CPE-FW-02-Main: add port forward → reachable → remove → unreachable
    When the operator adds a port forward "lan_http"
    Then the rule is observable on the CPE
    And a WAN client can reach the LAN service on the CPE's WAN IP
    When the operator removes the port forward "lan_http"
    Then a WAN client cannot reach the LAN service
