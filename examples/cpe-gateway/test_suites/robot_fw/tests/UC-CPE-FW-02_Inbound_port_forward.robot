*** Settings ***
Documentation    UC-CPE-FW-02 Inbound port forward.
...
...              As a CPE operator
...              I want to open a port forward from WAN to a LAN server
...              So that an external client can reach the LAN service via the CPE's WAN IP
Resource         ../resources/common.resource

*** Test Cases ***
UC-CPE-FW-02-Main: add port forward → reachable → remove → unreachable
    [Setup]    Setup Firewall Scenario    wan_server=WAN    wan_client=WAN    lan_server=LAN
    Operator Adds Port Forward    lan_http    80    lan_server    80
    Issues An HTTP GET Via CPE WAN IP On Port    wan_client    lan_server    80
    Is Reachable    lan_server
    Issues An HTTP GET To    lan_server    wan_server
    Is Reachable    wan_server
    Operator Removes Port Forward    lan_http
    Issues An HTTP GET Via CPE WAN IP On Port    wan_client    lan_server    80
    Is Not Reachable    lan_server
    Issues An HTTP GET To    lan_server    wan_server
    Is Reachable    wan_server

UC-CPE-FW-02-1.a: operator forwards the wrong external port
    [Setup]    Setup Firewall Scenario    wan_server=WAN    wan_client=WAN    lan_server=LAN
    Operator Adds Port Forward    lan_http_wrong    8080    lan_server    80
    Issues An HTTP GET Via CPE WAN IP On Port    wan_client    lan_server    80
    Is Not Reachable    lan_server
    Operator Removes Port Forward    lan_http_wrong
    Issues An HTTP GET To    lan_server    wan_server
    Is Reachable    wan_server
