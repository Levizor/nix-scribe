from nix_scribe.lib.parsers.smartd import (
    parse_smartd_conf,
    strip_smartd_mail_options,
)


def test_parse_smartd_conf_empty_and_comments() -> None:
    content = """\
# Sample configuration file for smartd
   # indented comment

"""
    assert parse_smartd_conf(content) == {
        "default": None,
        "devicescan": None,
        "devices": [],
    }


def test_parse_smartd_conf_devicescan_stops_parsing() -> None:
    content = """\
DEFAULT -a -I 194
/dev/sda -d sat
DEVICESCAN -H -m root -M exec /usr/libexec/smartmontools/smartdnotify -n standby,10,q
/dev/sdb -a
"""
    assert parse_smartd_conf(content) == {
        "default": ["-a", "-I", "194"],
        "devicescan": [
            "-H",
            "-m",
            "root",
            "-M",
            "exec",
            "/usr/libexec/smartmontools/smartdnotify",
            "-n",
            "standby,10,q",
        ],
        "devices": [{"device": "/dev/sda", "options": ["-d", "sat"]}],
    }


def test_parse_smartd_conf_line_continuations_and_inline_comments() -> None:
    content = """\
/dev/sda -a -o on \\
  -S on # inline comment
/dev/nvme0
"""
    assert parse_smartd_conf(content) == {
        "default": None,
        "devicescan": None,
        "devices": [
            {"device": "/dev/sda", "options": ["-a", "-o", "on", "-S", "on"]},
            {"device": "/dev/nvme0", "options": []},
        ],
    }


def test_strip_smartd_mail_options() -> None:
    tokens = [
        "-d",
        "removable",
        "-n",
        "standby",
        "-m",
        "root",
        "-M",
        "exec",
        "/usr/share/smartmontools/smartd-runner",
        "-H",
        "-M",
        "daily",
    ]
    assert strip_smartd_mail_options(tokens) == [
        "-d",
        "removable",
        "-n",
        "standby",
        "-H",
    ]
