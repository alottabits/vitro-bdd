*** Settings ***
Documentation    UC-CPE-FW-01 Default WAN-LAN deny posture.
...
...              As a CPE deployment baseline
...              I want WAN-originated probes to LAN to be denied without any operator rules
...              So that LAN hosts are isolated by default while LAN-originated egress works
Resource         ../resources/common.resource

*** Test Cases ***
UC-CPE-FW-01-Main: WAN cannot reach LAN HTTP; LAN can reach WAN
    [Setup]    Setup Firewall Scenario    wan_server=WAN    wan_client=WAN    lan_host=LAN
    Probes The CPE's WAN IP On Port    wan_client    80
    CPE Denies The Connection
    Issues An HTTP GET To    lan_host    wan_server
    Is Reachable    wan_server
