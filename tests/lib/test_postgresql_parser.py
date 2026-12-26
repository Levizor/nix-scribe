from nix_scribe.lib.parsers.postgresql import (
    parse_pg_hba_include,
    parse_pg_hba_lines,
    parse_postgresql_config,
)


def test_parse_postgresql_config_types_and_quoting() -> None:
    content = """\
# Full-line comment
listen_addresses = '*' # inline comment
port = 5433
max_connections 200
log_connections = on
log_disconnections = off
fsync = true
synchronous_commit = false
cpu_tuple_cost = 0.01
statement_timeout = 0
extra_float_digits = 1
shared_buffers = 256MB
log_line_prefix = '%m [%p] ''db=%d'' '
empty_str = ''
escaped = 'a\\nb\\tc\\\\d\\'e'
octal = '\\101\\040\\7'
unknown_escape = '\\x'
numeric_underscore = 1_000
auto_explain.log_min_duration = 500
"""
    entries = parse_postgresql_config(content)["entries"]
    settings = {e["key"]: e["value"] for e in entries}

    assert settings == {
        "listen_addresses": "*",
        "port": 5433,
        "max_connections": 200,
        "log_connections": True,
        "log_disconnections": False,
        "fsync": True,
        "synchronous_commit": False,
        "cpu_tuple_cost": 0.01,
        "statement_timeout": 0,
        "extra_float_digits": 1,
        "shared_buffers": "256MB",
        "log_line_prefix": "%m [%p] 'db=%d' ",
        "empty_str": "",
        "escaped": "a\nb\tc\\d'e",
        "octal": "A \x07",
        "unknown_escape": "x",
        "numeric_underscore": "1_000",
        "auto_explain.log_min_duration": 500,
    }


def test_parse_postgresql_config_includes_and_order() -> None:
    content = """\
port = 5432
include_dir = 'conf.d'
include '/etc/postgresql/extra.conf'
include_if_exists optional.conf
work_mem = '8MB'
"""
    entries = parse_postgresql_config(content)["entries"]
    assert entries == [
        {"kind": "setting", "key": "port", "value": 5432},
        {"kind": "include_dir", "key": "include_dir", "value": "conf.d"},
        {
            "kind": "include",
            "key": "include",
            "value": "/etc/postgresql/extra.conf",
        },
        {
            "kind": "include_if_exists",
            "key": "include_if_exists",
            "value": "optional.conf",
        },
        {"kind": "setting", "key": "work_mem", "value": "8MB"},
    ]


def test_parse_postgresql_config_ignores_unterminated_and_invalid() -> None:
    content = """\
bad line without value
bad-key = 1
unterminated = 'missing quote
trailing = 'value' garbage
empty_rhs =
valid = yes # trailing comment after unquoted
valid_quoted = 'ok' # trailing comment after quote
"""
    entries = parse_postgresql_config(content)["entries"]
    assert entries == [
        {"kind": "setting", "key": "valid", "value": True},
        {"kind": "setting", "key": "valid_quoted", "value": "ok"},
    ]


def test_parse_pg_hba_lines_strips_comments_and_blanks() -> None:
    content = """\
# PostgreSQL Client Authentication Configuration File

local   all             postgres                                peer
host    "app#db"        appuser         10.0.0.0/8              scram-sha-256 # allow LAN
host    "dir\\"         appuser         10.0.1.0/24             md5 # trailing backslash closes quote
hostssl my_db           my_user \\
        192.168.1.0/24 \\
        scram-sha-256
# continued \\
still comment
   # indented comment
host    all             all             127.0.0.1/32            md5
"""
    lines = parse_pg_hba_lines(content)["lines"]
    assert lines == [
        "local   all             postgres                                peer",
        'host    "app#db"        appuser         10.0.0.0/8              scram-sha-256',
        'host    "dir\\"         appuser         10.0.1.0/24             md5',
        "hostssl my_db           my_user         192.168.1.0/24         scram-sha-256",
        "host    all             all             127.0.0.1/32            md5",
    ]


def test_parse_pg_hba_include() -> None:
    assert parse_pg_hba_include("include_dir hba.d") == ("include_dir", "hba.d")
    assert parse_pg_hba_include('include "/etc/pg/extra rules.conf"') == (
        "include",
        "/etc/pg/extra rules.conf",
    )
    assert parse_pg_hba_include("include_if_exists opt.conf") == (
        "include_if_exists",
        "opt.conf",
    )
    assert parse_pg_hba_include('include "unterminated') is None
    assert parse_pg_hba_include("include a.conf b.conf") is None
    assert parse_pg_hba_include("host all all 127.0.0.1/32 md5") is None
