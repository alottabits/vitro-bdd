*** Settings ***
Documentation    UC-CPE-FW-05 Firewall persistence across reboot.
...
...              As a CPE operator
...              I want operator-added firewall rules to survive a reboot
...              So that policy doesn't silently revert after maintenance windows
...              or remote restarts
Resource         ../resources/common.resource

*** Test Cases ***
UC-CPE-FW-05-Main: reboot preserves operator-added rules
    [Setup]    Setup Firewall Scenario    wan_server=WAN    wan_client=WAN    lan_server=LAN
    Operator Adds Port Forward    lan_http    80    lan_server    80
    Issues An HTTP GET Via CPE WAN IP On Port    wan_client    lan_server    80
    Is Reachable    lan_server
    Issues An HTTP GET To    lan_server    wan_server
    Is Reachable    wan_server
    Operator Reboots The CPE
    CPE Returns To Service Within Seconds    120
    Recovers Its LAN Network Connectivity Within Seconds    lan_server    30
    Issues An HTTP GET Via CPE WAN IP On Port    wan_client    lan_server    80
    Is Reachable    lan_server
    Issues An HTTP GET To    lan_server    wan_server
    Is Reachable    wan_server
