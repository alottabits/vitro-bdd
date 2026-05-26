*** Settings ***
Documentation    Shared setup keywords for UC-CPE-FW-* Robot scenarios.
...              Imports the firewall keyword library once so individual
...              test files only need ``Resource    common.resource``.
Library          robotframework_vitro.VitroLibrary
Library          ../libraries/FirewallKeywords.py

*** Keywords ***
Setup Firewall Scenario
    [Documentation]    Two-step Background setup: reset the CPE firewall to
    ...                factory default and bind the scenario role names to
    ...                inventory devices by network location. The keyword
    ...                takes a free-keyword-arguments dict of role=LOCATION
    ...                pairs (e.g. ``wan_server=WAN  wan_client=WAN
    ...                lan_server=LAN``) and forwards it to
    ...                ``Discover Devices For Use Case``.
    [Arguments]        &{role_to_location}
    CPE Is In Its Factory-Default Firewall State
    Discover Devices For Use Case    &{role_to_location}
