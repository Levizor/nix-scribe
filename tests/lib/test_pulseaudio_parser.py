from nix_scribe.lib.parsers.pulseaudio import (
    format_pulse_conf,
    parse_pulse_conf,
    parse_pulse_list,
    parse_pulse_port,
    parse_pulse_script,
)


def test_parse_pulse_conf_comments_and_values() -> None:
    content = """\
    # Full line hash comment
    ; Full line semicolon comment
    .include /etc/pulse/daemon.conf.d/custom.conf

    ; default-sample-rate = 44100
    default-sample-rate = 48000 # inline comment
    resample-method = soxr-vhq ; trailing semicolon comment
    flat-volumes = no
    default-server = "unix:/run/pulse/native"
    """
    assert parse_pulse_conf(content) == {
        "default-sample-rate": "48000",
        "resample-method": "soxr-vhq",
        "flat-volumes": "no",
        "default-server": "unix:/run/pulse/native",
    }


def test_parse_pulse_conf_empty() -> None:
    assert parse_pulse_conf("") == {}
    assert parse_pulse_conf("; commented = yes\n# also = no\n") == {}


def test_parse_pulse_script_modules_and_directives() -> None:
    content = """\
    #!/usr/bin/pulseaudio -nF
    # Default PulseAudio script
    .fail

    .ifexists module-zeroconf-publish.so
    load-module module-zeroconf-publish
    .endif

    load-module module-zeroconf-discover
    load-module module-native-protocol-tcp \\
        port=4713 \\
        auth-anonymous=1 \\
        auth-ip-acl=127.0.0.1;192.168.1.0/24 # allow LAN
    load-module module-udev-detect tsched=0
    """
    parsed = parse_pulse_script(content)
    assert parsed == {
        "modules": [
            {"name": "module-zeroconf-publish", "args": {}, "raw_args": []},
            {"name": "module-zeroconf-discover", "args": {}, "raw_args": []},
            {
                "name": "module-native-protocol-tcp",
                "args": {
                    "port": "4713",
                    "auth-anonymous": "1",
                    "auth-ip-acl": "127.0.0.1;192.168.1.0/24",
                },
                "raw_args": [
                    "port=4713",
                    "auth-anonymous=1",
                    "auth-ip-acl=127.0.0.1;192.168.1.0/24",
                ],
            },
            {
                "name": "module-udev-detect",
                "args": {"tsched": "0"},
                "raw_args": ["tsched=0"],
            },
        ]
    }


def test_parse_pulse_script_empty() -> None:
    assert parse_pulse_script("# empty\n.fail\n") == {}


def test_pulse_helpers() -> None:
    assert format_pulse_conf({"a": "1", "b": "no"}) == "a = 1\nb = no"
    assert parse_pulse_port(" 4713 ") == 4713
    assert parse_pulse_port("0") == 0
    assert parse_pulse_port("65535") == 65535
    assert parse_pulse_port("70000") is None
    assert parse_pulse_port("-1") is None
    assert parse_pulse_port("abc") is None
    assert parse_pulse_list("127.0.0.1; 192.168.1.0/24 ; ") == [
        "127.0.0.1",
        "192.168.1.0/24",
    ]
    assert parse_pulse_list("") == []
