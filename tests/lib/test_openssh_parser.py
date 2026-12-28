from nix_scribe.lib.parsers.openssh import (
    OpenSshBlock,
    OpenSshDirective,
    parse_openssh_blocks,
    parse_openssh_config,
)


def test_parse_openssh_basic():
    content = """
    # Sample sshd_config
    Port 22
    Port 2222
    PermitRootLogin prohibit-password
    PasswordAuthentication no
    X11Forwarding yes
    HostKey /etc/ssh/ssh_host_rsa_key
    HostKey /etc/ssh/ssh_host_ed25519_key
    Banner /etc/issue.net
    """
    parsed = parse_openssh_config(content)

    assert parsed["Port"] == [22, 2222]
    assert parsed["PermitRootLogin"] == "prohibit-password"
    assert parsed["PasswordAuthentication"] is False
    assert parsed["X11Forwarding"] is True
    assert parsed["HostKey"] == [
        "/etc/ssh/ssh_host_rsa_key",
        "/etc/ssh/ssh_host_ed25519_key",
    ]
    assert parsed["Banner"] == "/etc/issue.net"


def test_parse_openssh_equals_separator():
    content = """
    PermitRootLogin = yes
    PasswordAuthentication = false
    Port = 22
    """
    parsed = parse_openssh_config(content)

    assert parsed["PermitRootLogin"] is True
    assert parsed["PasswordAuthentication"] is False
    assert parsed["Port"] == [22]


def test_parse_openssh_access_control_lists():
    content = """
    AllowUsers johnny deploy
    AllowUsers alice@10.0.0.*
    AllowGroups wheel ssh-users
    DenyUsers guest
    DenyGroups banned
    """
    parsed = parse_openssh_config(content)

    assert parsed["AllowUsers"] == ["johnny", "deploy", "alice@10.0.0.*"]
    assert parsed["AllowGroups"] == ["wheel", "ssh-users"]
    assert parsed["DenyUsers"] == ["guest"]
    assert parsed["DenyGroups"] == ["banned"]


def test_parse_openssh_blocks_preserves_sections_and_raw_values():
    content = """
    Include /etc/ssh/ssh_config.d/*.conf

    Host *
        ForwardX11 no
        SendEnv LANG LC_*

    Match final all
        GSSAPIAuthentication yes

    host bastion
        Port = 2222
        PasswordAuthentication no
    """
    blocks = parse_openssh_blocks(content)["blocks"]

    assert blocks == [
        OpenSshBlock(
            keyword=None,
            pattern=None,
            directives=(
                OpenSshDirective(
                    key="Include",
                    value="/etc/ssh/ssh_config.d/*.conf",
                    raw_value="/etc/ssh/ssh_config.d/*.conf",
                ),
            ),
        ),
        OpenSshBlock(
            keyword="Host",
            pattern="*",
            directives=(
                OpenSshDirective(key="ForwardX11", value=False, raw_value="no"),
                OpenSshDirective(
                    key="SendEnv", value="LANG LC_*", raw_value="LANG LC_*"
                ),
            ),
        ),
        OpenSshBlock(
            keyword="Match",
            pattern="final all",
            directives=(
                OpenSshDirective(
                    key="GSSAPIAuthentication", value="yes", raw_value="yes"
                ),
            ),
        ),
        OpenSshBlock(
            keyword="Host",
            pattern="bastion",
            directives=(
                OpenSshDirective(key="Port", value=2222, raw_value="2222"),
                OpenSshDirective(
                    key="PasswordAuthentication", value=False, raw_value="no"
                ),
            ),
        ),
    ]


def test_parse_openssh_preserves_single_quote_char():
    parsed = parse_openssh_config('Banner "\n')
    assert parsed["Banner"] == '"'
