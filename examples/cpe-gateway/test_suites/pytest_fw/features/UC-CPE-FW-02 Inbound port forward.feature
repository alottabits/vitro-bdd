Feature: UC-CPE-FW-02 Inbound port forward

  As a CPE operator
  I want to open a port forward from WAN to a LAN host
  So that an external client can reach the LAN service via the CPE's WAN IP

  Background:
    Given the CPE is in its factory-default firewall state
    And the following devices are required for this use case:
      | role        | network_location |
      | wan_client  | WAN              |
      | lan_host    | LAN              |
    And the lan_host runs an HTTP service on port 80

  Scenario: UC-CPE-FW-02-Main: add port forward → reachable → remove → unreachable
    When the operator adds a port forward "lan_http" from WAN port 80 to the lan_host on port 80
    Then the rule is observable on the CPE
    And the wan_client can reach the lan_host service on the CPE's WAN IP
    When the operator removes the port forward "lan_http"
    Then the wan_client cannot reach the lan_host service
