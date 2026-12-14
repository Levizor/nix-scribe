from nix_scribe.lib.parsers.ld_so_conf import parse_ld_so_conf


def test_parse_ld_so_conf_paths_and_comments() -> None:
    content = """\
    # PipeWire JACK library path
    /usr/lib64/pipewire-0.3/jack/

    /usr/local/lib
    """
    assert parse_ld_so_conf(content) == {
        "paths": ["/usr/lib64/pipewire-0.3/jack/", "/usr/local/lib"]
    }


def test_parse_ld_so_conf_empty() -> None:
    assert parse_ld_so_conf("") == {}
    assert parse_ld_so_conf("# only comments\n   \n") == {}
