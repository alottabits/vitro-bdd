Feature: UC-CPE-FW-02 Inbound port forward

  As a CPE operator
  I want to open a port forward from WAN to a LAN server
  So that an external client can reach the LAN service via the CPE's WAN IP

  Background:
    Given the CPE is in its factory-default firewall state
    And the following devices are required for this use case:
      | role        | network_location |
      | wan_server  | WAN              |
      | wan_client  | WAN              |
      | lan_server  | LAN              |

  Scenario: UC-CPE-FW-02-Main: add port forward → reachable → remove → unreachable
    When the operator adds a port forward "lan_http" from WAN port 80 to the lan_server on port 80
    And the wan_client issues an HTTP GET to the lan_server via the CPE's WAN IP on port 80
    Then the lan_server is reachable
    When the lan_server issues an HTTP GET to the wan_server
    Then the wan_server is reachable
    When the operator removes the port forward "lan_http"
    And the wan_client issues an HTTP GET to the lan_server via the CPE's WAN IP on port 80
    Then the lan_server is not reachable
    When the lan_server issues an HTTP GET to the wan_server
    Then the wan_server is reachable

  Scenario: UC-CPE-FW-02-1.a: operator forwards the wrong external port
    When the operator adds a port forward "lan_http_wrong" from WAN port 8080 to the lan_server on port 80
    And the wan_client issues an HTTP GET to the lan_server via the CPE's WAN IP on port 80
    Then the lan_server is not reachable
    When the operator removes the port forward "lan_http_wrong"
    And the lan_server issues an HTTP GET to the wan_server
    Then the wan_server is reachable
