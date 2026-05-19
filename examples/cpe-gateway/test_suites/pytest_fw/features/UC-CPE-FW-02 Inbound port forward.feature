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
      | lan_server    | LAN              |
    And the lan_server runs an HTTP service on port 80
    And the wan_server runs an HTTP service on port 80

  Scenario: UC-CPE-FW-02-Main: add port forward → reachable → remove → unreachable
    When the operator adds a port forward "lan_http" from WAN port 80 to the lan_server on port 80
    Then the wan_client can reach the lan_server service on the CPE's WAN IP
    And the lan_server can still issue an HTTP GET to the wan_server
    When the operator removes the port forward "lan_http"
    Then the wan_client cannot reach the lan_server service
    And the lan_server can still issue an HTTP GET to the wan_server

  Scenario: UC-CPE-FW-02-1.a: operator forwards the wrong external port
    When the operator adds a port forward "lan_http_wrong" from WAN port 8080 to the lan_server on port 80
    Then the wan_client cannot reach the lan_server on the CPE's WAN IP port 80
    When the operator removes the port forward "lan_http_wrong"
    Then the wan_client cannot reach the lan_server service
    And the lan_server can still issue an HTTP GET to the wan_server
