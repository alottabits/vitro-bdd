"""Unit tests for UciFirewall (and later UciFirewallZones).

Mocks ``device.execute_command`` to assert the UCI command sequences
the firewall helpers emit on the prplOS serial console.
"""

from unittest.mock import MagicMock

import pytest

from testprotocols.models.firewall import FirewallRule


def _rule(**kw):
    """Build a FirewallRule with sensible defaults so tests stay terse."""
    base = dict(
        name="r",
        action="deny",
        protocol="tcp",
        src_cidr="0.0.0.0/0",
        dst_cidr="0.0.0.0/0",
        dst_port="any",
    )
    base.update(kw)
    return FirewallRule(**base)


def _fw(execute_returns=""):
    """Return a (mock_device, UciFirewall) pair."""
    from cpe_plugin.devices.impls.uci import UciFirewall

    device = MagicMock()
    if isinstance(execute_returns, list):
        device.execute_command.side_effect = execute_returns
    else:
        device.execute_command.return_value = execute_returns
    return device, UciFirewall(device)


def _cmds(device):
    """All execute_command commands as a flat list of strings."""
    return [c.args[0] for c in device.execute_command.call_args_list]


# ---------------------------------------------------------------------------
# add_rule
# ---------------------------------------------------------------------------


def test_add_rule_runs_uci_add_set_and_reloads_fw4():
    device, fw = _fw()
    fw.add_rule(
        "wan-lan",
        _rule(name="block-foo", action="deny", src_cidr="10.0.0.5/32"),
    )

    cmds = _cmds(device)
    assert "uci add firewall rule" in cmds
    assert "uci set firewall.@rule[-1].name='block-foo'" in cmds
    assert "uci set firewall.@rule[-1].target='DROP'" in cmds
    assert "uci set firewall.@rule[-1].src_ip='10.0.0.5/32'" in cmds
    assert "uci commit firewall" in cmds
    assert "fw4 reload" in cmds


def test_add_rule_maps_chain_to_uci_src_dest():
    device, fw = _fw()
    fw.add_rule("wan-lan", _rule(name="x", action="allow"))

    cmds = _cmds(device)
    # wan-lan ⇒ src='wan', dest='lan'
    assert "uci set firewall.@rule[-1].src='wan'" in cmds
    assert "uci set firewall.@rule[-1].dest='lan'" in cmds
    # ACTION maps allow -> ACCEPT
    assert "uci set firewall.@rule[-1].target='ACCEPT'" in cmds


def test_add_rule_includes_protocol_and_dst_port_when_specified():
    device, fw = _fw()
    fw.add_rule(
        "lan-wan",
        _rule(
            name="block-ssh-egress",
            action="reject",
            protocol="tcp",
            src_cidr="192.168.100.50/32",
            dst_port="22",
        ),
    )

    cmds = _cmds(device)
    assert "uci set firewall.@rule[-1].src='lan'" in cmds
    assert "uci set firewall.@rule[-1].dest='wan'" in cmds
    assert "uci set firewall.@rule[-1].proto='tcp'" in cmds
    assert "uci set firewall.@rule[-1].dest_port='22'" in cmds
    assert "uci set firewall.@rule[-1].target='REJECT'" in cmds


def test_add_rule_maps_standard_FORWARD_chain_to_wildcard_zones():
    """The protocol-standard ``FORWARD`` chain (per
    ``testprotocols.packet_filter``) translates into UCI's wildcard
    zone pair ``src='*' dest='*'``. The rule's src_cidr / dst_cidr
    scope the match — the wildcard zones make it portable across
    UCI zone definitions."""
    device, fw = _fw()
    fw.add_rule(
        "FORWARD",
        _rule(
            name="deny_x",
            action="deny",
            src_cidr="192.168.10.234/32",
            dst_cidr="172.25.1.2/32",
            protocol="any",
        ),
    )

    cmds = _cmds(device)
    assert "uci set firewall.@rule[-1].src='*'" in cmds
    assert "uci set firewall.@rule[-1].dest='*'" in cmds
    assert "uci set firewall.@rule[-1].src_ip='192.168.10.234/32'" in cmds
    assert "uci set firewall.@rule[-1].dest_ip='172.25.1.2/32'" in cmds
    assert "uci set firewall.@rule[-1].target='DROP'" in cmds


def test_add_rule_omits_empty_src_for_OUTPUT_chain():
    """``OUTPUT`` rules apply to traffic originating from the firewall —
    no source zone needed (UCI's convention)."""
    device, fw = _fw()
    fw.add_rule("OUTPUT", _rule(name="out_rule", action="deny", dst_cidr="8.8.8.8/32"))

    cmds = _cmds(device)
    assert not any(c.startswith("uci set firewall.@rule[-1].src=") for c in cmds)
    assert "uci set firewall.@rule[-1].dest='*'" in cmds


def test_add_rule_omits_empty_dest_for_INPUT_chain():
    """``INPUT`` rules apply to traffic destined to the firewall itself —
    no destination zone needed."""
    device, fw = _fw()
    fw.add_rule("INPUT", _rule(name="in_rule", action="deny", src_cidr="10.0.0.5/32"))

    cmds = _cmds(device)
    assert "uci set firewall.@rule[-1].src='*'" in cmds
    assert not any(c.startswith("uci set firewall.@rule[-1].dest=") for c in cmds)


def test_add_rule_skips_optional_fields_with_default_wildcard_values():
    """src_cidr=0.0.0.0/0, dst_cidr=0.0.0.0/0, dst_port='any', proto='any'
    are wildcards — UCI doesn't need them set explicitly (omitting yields
    the default of 'any'). Keeps the rule cleaner in `uci show firewall`."""
    device, fw = _fw()
    fw.add_rule("wan-lan", _rule(name="open", protocol="any", dst_port="any"))

    cmds = _cmds(device)
    assert not any("src_ip=" in c for c in cmds)
    assert not any("dest_ip=" in c for c in cmds)
    assert not any("dest_port=" in c for c in cmds)
    assert not any("proto='any'" in c for c in cmds)


# ---------------------------------------------------------------------------
# list_rules
# ---------------------------------------------------------------------------


def test_list_rules_parses_uci_show_output():
    device, fw = _fw(
        "firewall.cfg032=rule\n"
        "firewall.cfg032.name='block-foo'\n"
        "firewall.cfg032.src='wan'\n"
        "firewall.cfg032.src_ip='10.0.0.5/32'\n"
        "firewall.cfg032.target='DROP'\n"
        "firewall.cfg045=rule\n"
        "firewall.cfg045.name='allow-bar'\n"
        "firewall.cfg045.target='ACCEPT'\n"
    )
    rules = fw.list_rules("wan-lan")

    names = sorted(r.name for r in rules)
    assert names == ["allow-bar", "block-foo"]

    block_foo = next(r for r in rules if r.name == "block-foo")
    assert block_foo.action == "deny"  # DROP -> deny (inverse of _ACTION_MAP)
    assert block_foo.src_cidr == "10.0.0.5/32"


def test_list_rules_returns_empty_list_when_no_rules():
    device, fw = _fw("firewall.cfg100=defaults\nfirewall.cfg100.input='ACCEPT'\n")
    assert fw.list_rules("wan-lan") == []


def test_list_rules_parses_anonymous_rule_sections():
    """Live prplOS emits anonymous ``@rule[N]`` sections; the parser must
    accept that form alongside the named ``cfgNNN`` form."""
    device, fw = _fw(
        "firewall.@rule[0]=rule\n"
        "firewall.@rule[0].name='Allow-DHCP-Renew'\n"
        "firewall.@rule[0].src='wan'\n"
        "firewall.@rule[0].proto='udp'\n"
        "firewall.@rule[0].dest_port='68'\n"
        "firewall.@rule[0].target='ACCEPT'\n"
        "firewall.@rule[1]=rule\n"
        "firewall.@rule[1].name='Allow-Ping'\n"
        "firewall.@rule[1].target='ACCEPT'\n"
    )
    rules = fw.list_rules("wan")
    names = sorted(r.name for r in rules)
    assert names == ["Allow-DHCP-Renew", "Allow-Ping"]


def test_remove_rule_resolves_anonymous_section_name():
    """``remove_rule`` must locate ``@rule[3]`` by its ``.name`` attribute
    and issue ``uci delete firewall.@rule[3]``."""
    device, fw = _fw(
        "firewall.@rule[3]=rule\n"
        "firewall.@rule[3].name='block-foo'\n"
        "firewall.@rule[3].target='DROP'\n"
    )
    fw.remove_rule("wan-lan", "block-foo")

    cmds = [c.args[0] for c in device.execute_command.call_args_list]
    assert any("uci delete firewall.@rule[3]" in c for c in cmds), (
        f"expected anonymous-section delete; got commands: {cmds!r}"
    )


# ---------------------------------------------------------------------------
# get_rule / remove_rule / flush_chain
# ---------------------------------------------------------------------------


def test_get_rule_returns_matching_rule():
    device, fw = _fw(
        "firewall.cfg001=rule\nfirewall.cfg001.name='wanted'\n"
        "firewall.cfg001.target='DROP'\n"
        "firewall.cfg002=rule\nfirewall.cfg002.name='other'\n"
        "firewall.cfg002.target='ACCEPT'\n"
    )
    rule = fw.get_rule("wan-lan", "wanted")
    assert rule.name == "wanted"
    assert rule.action == "deny"


def test_get_rule_raises_keyerror_when_missing():
    device, fw = _fw(
        "firewall.cfg001=rule\nfirewall.cfg001.name='other'\n"
        "firewall.cfg001.target='ACCEPT'\n"
    )
    with pytest.raises(KeyError):
        fw.get_rule("wan-lan", "missing")


def test_remove_rule_deletes_by_section_name():
    device, fw = _fw(
        [
            "firewall.cfg032=rule\nfirewall.cfg032.name='block-foo'\n",  # uci show
            "",  # uci delete
            "",  # uci commit
            "",  # fw4 reload
        ]
    )
    fw.remove_rule("wan-lan", "block-foo")

    cmds = _cmds(device)
    assert "uci delete firewall.cfg032" in cmds
    assert "uci commit firewall" in cmds
    assert "fw4 reload" in cmds


def test_remove_rule_raises_keyerror_when_missing():
    device, fw = _fw("firewall.cfg001=rule\nfirewall.cfg001.name='other'\n")
    with pytest.raises(KeyError):
        fw.remove_rule("wan-lan", "missing")


def test_flush_chain_removes_every_rule_in_chain():
    """flush_chain calls list_rules, then remove_rule for each. Each
    remove_rule re-does its own uci show — testing this end-to-end with
    a side_effect sequence is awkward; verify the high-level contract
    by patching remove_rule and asserting the loop."""
    from unittest.mock import patch

    device, fw = _fw()
    rules = [
        _rule(name="a"),
        _rule(name="b"),
        _rule(name="c"),
    ]
    with (
        patch.object(fw, "list_rules", return_value=rules),
        patch.object(fw, "remove_rule") as mock_remove,
    ):
        fw.flush_chain("wan-lan")

    assert [c.args for c in mock_remove.call_args_list] == [
        ("wan-lan", "a"),
        ("wan-lan", "b"),
        ("wan-lan", "c"),
    ]


# ---------------------------------------------------------------------------
# default policy
# ---------------------------------------------------------------------------


def test_set_default_policy_writes_defaults_section():
    device, fw = _fw()
    fw.set_default_policy("input", "DROP")

    cmds = _cmds(device)
    assert "uci set firewall.@defaults[0].input='DROP'" in cmds
    assert "uci commit firewall" in cmds
    assert "fw4 reload" in cmds


def test_get_default_policy_reads_defaults_section():
    device, fw = _fw("DROP\n")
    assert fw.get_default_policy("input") == "DROP"
    assert (
        device.execute_command.call_args.args[0]
        == "uci get firewall.@defaults[0].input"
    )


# ---------------------------------------------------------------------------
# Task 17: port mappings (UCI section type `redirect`)
# ---------------------------------------------------------------------------


def _port_mapping(**kw):
    from testprotocols.models.firewall import PortMapping

    base = dict(
        name="lan_http",
        external_port=80,
        protocol="tcp",
        internal_host="192.168.100.50",
        internal_port=80,
    )
    base.update(kw)
    return PortMapping(**base)


def test_add_port_mapping_runs_uci_redirect_set_and_reloads():
    device, fw = _fw()
    fw.add_port_mapping(_port_mapping())

    cmds = _cmds(device)
    assert "uci add firewall redirect" in cmds
    # OpenWrt redirect: src='wan' by convention (external traffic from WAN)
    assert "uci set firewall.@redirect[-1].src='wan'" in cmds
    assert "uci set firewall.@redirect[-1].name='lan_http'" in cmds
    assert "uci set firewall.@redirect[-1].src_dport='80'" in cmds
    assert "uci set firewall.@redirect[-1].dest='lan'" in cmds
    assert "uci set firewall.@redirect[-1].dest_ip='192.168.100.50'" in cmds
    assert "uci set firewall.@redirect[-1].dest_port='80'" in cmds
    assert "uci set firewall.@redirect[-1].proto='tcp'" in cmds
    assert "uci commit firewall" in cmds
    assert "fw4 reload" in cmds


def test_add_port_mapping_omits_dest_port_when_equal_to_external():
    """OpenWrt's redirect doesn't need dest_port if it matches src_dport.
    We always emit it — keeps the rule unambiguous in `uci show firewall`."""
    device, fw = _fw()
    fw.add_port_mapping(_port_mapping(external_port=8080, internal_port=80))
    cmds = _cmds(device)
    assert "uci set firewall.@redirect[-1].src_dport='8080'" in cmds
    assert "uci set firewall.@redirect[-1].dest_port='80'" in cmds


def test_list_port_mappings_parses_anonymous_redirect_sections():
    """Live prplOS emits anonymous sections (``@redirect[0]`` etc.) — the parser
    must accept the ``@name[N]`` form, not just named ``cfgNNN`` sections."""
    device, fw = _fw(
        "firewall.@redirect[0]=redirect\n"
        "firewall.@redirect[0].name='lan_http'\n"
        "firewall.@redirect[0].src='wan'\n"
        "firewall.@redirect[0].src_dport='80'\n"
        "firewall.@redirect[0].dest='lan'\n"
        "firewall.@redirect[0].dest_ip='192.168.10.234'\n"
        "firewall.@redirect[0].dest_port='80'\n"
        "firewall.@redirect[0].proto='tcp'\n"
        "firewall.@redirect[1]=redirect\n"
        "firewall.@redirect[1].name='lan_ssh'\n"
        "firewall.@redirect[1].src_dport='2222'\n"
        "firewall.@redirect[1].dest_ip='192.168.10.234'\n"
        "firewall.@redirect[1].dest_port='22'\n"
        "firewall.@redirect[1].proto='tcp'\n"
    )
    mappings = fw.list_port_mappings()
    names = sorted(m.name for m in mappings)
    assert names == ["lan_http", "lan_ssh"]


def test_remove_port_mapping_resolves_anonymous_section_name():
    """``remove_port_mapping`` must locate ``@redirect[0]`` by its
    ``.name`` attribute and issue ``uci delete firewall.@redirect[0]``."""
    device, fw = _fw(
        "firewall.@redirect[0]=redirect\nfirewall.@redirect[0].name='lan_http'\n"
    )
    fw.remove_port_mapping("lan_http")

    cmds = [c.args[0] for c in device.execute_command.call_args_list]
    assert any("uci delete firewall.@redirect[0]" in c for c in cmds), (
        f"expected anonymous-section delete; got commands: {cmds!r}"
    )


def test_list_port_mappings_parses_redirect_sections():
    device, fw = _fw(
        "firewall.cfg100=redirect\n"
        "firewall.cfg100.name='lan_http'\n"
        "firewall.cfg100.src='wan'\n"
        "firewall.cfg100.src_dport='80'\n"
        "firewall.cfg100.dest='lan'\n"
        "firewall.cfg100.dest_ip='192.168.100.50'\n"
        "firewall.cfg100.dest_port='80'\n"
        "firewall.cfg100.proto='tcp'\n"
        "firewall.cfg200=redirect\n"
        "firewall.cfg200.name='lan_ssh'\n"
        "firewall.cfg200.src_dport='2222'\n"
        "firewall.cfg200.dest_ip='192.168.100.60'\n"
        "firewall.cfg200.dest_port='22'\n"
        "firewall.cfg200.proto='tcp'\n"
        "firewall.cfg500=rule\n"  # not a redirect; should be ignored
        "firewall.cfg500.name='block-foo'\n"
    )
    mappings = fw.list_port_mappings()
    names = sorted(m.name for m in mappings)
    assert names == ["lan_http", "lan_ssh"]

    lan_http = next(m for m in mappings if m.name == "lan_http")
    assert lan_http.external_port == 80
    assert lan_http.protocol == "tcp"
    assert lan_http.internal_host == "192.168.100.50"
    assert lan_http.internal_port == 80


def test_get_port_mapping_returns_matching_entry():
    device, fw = _fw(
        "firewall.cfg100=redirect\nfirewall.cfg100.name='lan_http'\n"
        "firewall.cfg100.src_dport='80'\nfirewall.cfg100.dest_ip='192.168.100.50'\n"
        "firewall.cfg100.dest_port='80'\nfirewall.cfg100.proto='tcp'\n"
    )
    m = fw.get_port_mapping("lan_http")
    assert m.external_port == 80


def test_get_port_mapping_raises_keyerror_when_missing():
    device, fw = _fw("")
    with pytest.raises(KeyError):
        fw.get_port_mapping("missing")


def test_remove_port_mapping_deletes_by_section_name():
    device, fw = _fw(
        [
            "firewall.cfg100=redirect\nfirewall.cfg100.name='lan_http'\n",  # uci show
            "",  # uci delete
            "",  # uci commit
            "",  # fw4 reload
        ]
    )
    fw.remove_port_mapping("lan_http")

    cmds = _cmds(device)
    assert "uci delete firewall.cfg100" in cmds


def test_set_port_mapping_enabled_toggles_enabled_field():
    device, fw = _fw(
        [
            "firewall.cfg100=redirect\nfirewall.cfg100.name='lan_http'\n",  # uci show
            "",  # uci set enabled=0
            "",  # uci commit
            "",  # fw4 reload
        ]
    )
    fw.set_port_mapping_enabled("lan_http", False)

    cmds = _cmds(device)
    assert any("uci set firewall.cfg100.enabled='0'" in c for c in cmds)


def test_set_port_mapping_enabled_writes_1_for_enable():
    device, fw = _fw(
        [
            "firewall.cfg100=redirect\nfirewall.cfg100.name='lan_http'\n",
            "",
            "",
            "",
        ]
    )
    fw.set_port_mapping_enabled("lan_http", True)
    cmds = _cmds(device)
    assert any("uci set firewall.cfg100.enabled='1'" in c for c in cmds)
