from nix_scribe.lib.parsers.ufw import parse_ufw_rules

SAMPLE_USER_RULES = """\
*filter
:ufw-user-input - [0:0]
:ufw-user-output - [0:0]
:ufw-user-forward - [0:0]
:ufw-user-limit - [0:0]
:ufw-user-limit-accept - [0:0]
### RULES ###

### tuple ### allow tcp 22 0.0.0.0/0 any 0.0.0.0/0 in
-A ufw-user-input -p tcp --dport 22 -j ACCEPT -m comment --comment '-j DROP fake'

### tuple ### allow tcp 80,443,8000:8010 0.0.0.0/0 any 0.0.0.0/0 in_eth0
-A ufw-user-input -i eth0 -p tcp -m multiport --dports 80,443,8000:8010 -j ACCEPT

### tuple ### allow tcp 5432 0.0.0.0/0 any 192.168.1.0/24 in
-A ufw-user-input -p tcp --dport 5432 -s 192.168.1.0/24 -j ACCEPT

### tuple ### allow any any 0.0.0.0/0 any 0.0.0.0/0 in_wg0
-A ufw-user-input -i wg0 -j ACCEPT

### tuple ### limit tcp 2222 0.0.0.0/0 any 0.0.0.0/0 in
-A ufw-user-input -p tcp --dport 2222 -m conntrack --ctstate NEW -m recent --set
-A ufw-user-input -p tcp --dport 2222 -j ufw-user-limit-accept

### END RULES ###
-A ufw-user-limit -m limit --limit 3/minute -j LOG --log-prefix "[UFW LIMIT BLOCK] "
-A ufw-user-limit -j REJECT
-A ufw-user-limit-accept -j ACCEPT
COMMIT
"""


def test_parse_ufw_rules_extracts_rules_and_preserves_comments() -> None:
    parsed = parse_ufw_rules(SAMPLE_USER_RULES)
    rules = parsed["rules"]

    assert len(rules) == 9

    ssh = rules[0]
    assert ssh["table"] == "filter"
    assert ssh["chain"] == "ufw-user-input"
    assert ssh["protocol"] == "tcp"
    assert ssh["dports"] == [(22, 22)]
    assert ssh["target"] == "ACCEPT"
    assert ssh["modules"] == ["comment"]
    assert ssh["negated"] is False

    multiport = rules[1]
    assert multiport["in_interface"] == "eth0"
    assert multiport["protocol"] == "tcp"
    assert multiport["dports"] == [(80, 80), (443, 443), (8000, 8010)]
    assert multiport["modules"] == ["multiport"]

    src_restricted = rules[2]
    assert src_restricted["source"] == "192.168.1.0/24"
    assert src_restricted["dports"] == [(5432, 5432)]

    wg = rules[3]
    assert wg["in_interface"] == "wg0"
    assert wg["protocol"] is None
    assert wg["dports"] == []
    assert wg["target"] == "ACCEPT"

    limit_accept = rules[5]
    assert limit_accept["dports"] == [(2222, 2222)]
    assert limit_accept["target"] == "ufw-user-limit-accept"


def test_parse_ufw_rules_tracks_tables_and_negation() -> None:
    content = """\
*nat
-A PREROUTING -p tcp --dport 80 -j REDIRECT
COMMIT
*filter
-A ufw-user-input ! -i eth0 -p tcp --dport 8080 -j ACCEPT
-A ufw-before-input -p icmp --icmp-type echo-request -j DROP
-A ufw-before-input -p udp --sport 67 --dport 68 -j ACCEPT
COMMIT
"""
    rules = parse_ufw_rules(content)["rules"]

    assert len(rules) == 4
    assert rules[0]["table"] == "nat"
    assert rules[0]["chain"] == "PREROUTING"

    assert rules[1]["table"] == "filter"
    assert rules[1]["negated"] is True
    assert rules[1]["in_interface"] == "eth0"

    assert rules[2]["protocol"] == "icmp"
    assert rules[2]["icmp_type"] == "echo-request"
    assert rules[2]["target"] == "DROP"

    assert rules[3]["sports"] == [(67, 67)]
    assert rules[3]["dports"] == [(68, 68)]


def test_parse_ufw_rules_skips_unbalanced_quotes_without_failing() -> None:
    content = """\
*filter
-A ufw-user-input -p tcp --dport 22 -j ACCEPT -m comment --comment 'unclosed
-A ufw-user-input -p tcp --dport 443 -j ACCEPT
COMMIT
"""
    rules = parse_ufw_rules(content)["rules"]

    assert len(rules) == 1
    assert rules[0]["dports"] == [(443, 443)]


def test_parse_ufw_rules_port_ranges_and_before_rules_icmp() -> None:
    content = """\
*filter
-A ufw-user-input -p tcp --dport 8080:8080 -j ACCEPT
-A ufw-user-input -p tcp --dport 70000 -j ACCEPT
-A ufw-user-input -p tcp --dport 9000:8000 -j ACCEPT
-A ufw-before-input -p icmp --icmp-type 8 -j REJECT
-A ufw-before-input -p icmp --icmp-type echo-request -j ACCEPT
COMMIT
"""
    rules = parse_ufw_rules(content)["rules"]

    assert rules[0]["dports"] == [(8080, 8080)]
    assert rules[1]["dports"] == []
    assert rules[2]["dports"] == []
    assert rules[3]["chain"] == "ufw-before-input"
    assert rules[3]["icmp_type"] == "8"
    assert rules[3]["target"] == "REJECT"
    assert rules[4]["icmp_type"] == "echo-request"
    assert rules[4]["target"] == "ACCEPT"
