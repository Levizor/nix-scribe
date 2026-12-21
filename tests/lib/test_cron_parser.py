from nix_scribe.lib.parsers.cron import parse_crontab

SAMPLE_CRONTAB = """\
# /etc/crontab: system-wide crontab
SHELL=/bin/sh
PATH=/usr/local/sbin:/usr/local/bin:/sbin:/bin:/usr/sbin:/usr/bin
MAILTO="ops@example.com"

# m h dom mon dow user command
17 * * * * root cd / && run-parts --report /etc/cron.hourly
@reboot root /usr/local/bin/startup.sh
@daily alice echo "hello world" > /tmp/daily.log
"""


def test_parse_crontab_env_and_jobs() -> None:
    result = parse_crontab(SAMPLE_CRONTAB)
    assert result["env"] == {
        "SHELL": "/bin/sh",
        "PATH": "/usr/local/sbin:/usr/local/bin:/sbin:/bin:/usr/sbin:/usr/bin",
        "MAILTO": "ops@example.com",
    }
    assert result["jobs"] == [
        "17 * * * * root cd / && run-parts --report /etc/cron.hourly",
        "@reboot root /usr/local/bin/startup.sh",
        '@daily alice echo "hello world" > /tmp/daily.log',
    ]


def test_parse_crontab_empty_mailto_and_quotes() -> None:
    content = """\
MAILTO=""
FOO = 'bar baz'
EMPTY=
"""
    result = parse_crontab(content)
    assert result["env"] == {
        "MAILTO": "",
        "FOO": "bar baz",
        "EMPTY": "",
    }
    assert result["jobs"] == []


def test_parse_crontab_comments_and_malformed_lines() -> None:
    content = """\
# comment
   # indented comment

not enough fields here
@daily onlyuser
"""
    assert parse_crontab(content) == {"env": {}, "jobs": []}
