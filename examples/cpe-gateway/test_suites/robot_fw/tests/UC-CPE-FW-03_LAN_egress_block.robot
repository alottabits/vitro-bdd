*** Settings ***
Documentation    UC-CPE-FW-03 LAN egress block.
...
...              As a CPE admin
...              I want to block a LAN client's egress to a specific WAN destination
...              So that targeted policy is enforceable from the configuration channel
Resource         ../resources/common.resource

*** Test Cases ***
UC-CPE-FW-03-Main: egress block is enforced; control destination unaffected
    [Setup]    Setup Firewall Scenario    wan_blocked=WAN    wan_other=WAN    lan_client=LAN
    Admin Adds Egress Deny Rule For To    lan_client    wan_blocked
    Issues An HTTP GET To    lan_client    wan_blocked
    Is Not Reachable    wan_blocked
    Issues An HTTP GET To    lan_client    wan_other
    Is Reachable    wan_other
    Admin Removes Egress Deny Rule For To    lan_client    wan_blocked
    Issues An HTTP GET To    lan_client    wan_blocked
    Is Reachable    wan_blocked
