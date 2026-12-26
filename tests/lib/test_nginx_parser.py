from pathlib import Path

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.parsers.nginx import (
    NginxDirective,
    NginxListen,
    format_nginx_directive,
    format_nginx_directives,
    load_nginx_config,
    parse_nginx_bool,
    parse_nginx_config,
    parse_nginx_listen,
    parse_nginx_upstream_server,
)


def test_parse_nginx_bool() -> None:
    assert parse_nginx_bool("on") is True
    assert parse_nginx_bool("ON") is True
    assert parse_nginx_bool("off") is False
    assert parse_nginx_bool("Off") is False
    assert parse_nginx_bool("true") is None
    assert parse_nginx_bool("1") is None


def test_parse_nested_blocks_comments_and_quotes() -> None:
    content = """\
# main comment
worker_processes auto; # inline comment

events {
    worker_connections 1024;
}

http {
    log_format main '$remote_addr "$request" '
                    '$status $body_bytes_sent';
    add_header X-Test "hello world; #notcomment";

    server {
        listen 443 ssl;
        server_name example.com www.example.com;

        location ~ \\.php$ {
            return 404;
        }
        if ($host = example.com) {
            return 301 "https://example.com$request_uri";
        }
    }
}
"""
    ast = parse_nginx_config(content)
    assert [d.name for d in ast] == ["worker_processes", "events", "http"]
    assert ast[0].args == ("auto",)

    http = ast[2]
    assert http.children is not None
    log_fmt = http.children[0]
    assert log_fmt.name == "log_format"
    assert log_fmt.args[0] == "main"
    assert '"$request"' in log_fmt.args[1]

    header = http.children[1]
    assert header.args == ("X-Test", "hello world; #notcomment")
    assert (
        format_nginx_directive(header)
        == 'add_header X-Test "hello world; #notcomment";'
    )

    server = http.children[2]
    assert server.name == "server"
    assert server.children is not None
    loc = server.children[2]
    assert loc.name == "location"
    assert loc.value == r"~ \.php$"

    if_block = server.children[3]
    assert if_block.name == "if"
    assert if_block.raw_args == "($host = example.com)"
    assert (
        format_nginx_directive(if_block)
        == 'if ($host = example.com) {\n  return 301 "https://example.com$request_uri";\n}'
    )


def test_parse_malformed_braces_and_unterminated() -> None:
    ast = parse_nginx_config("http { server { listen 80; } } } dangling_directive")
    assert len(ast) == 1
    assert ast[0].name == "http"
    assert ast[0].children is not None
    assert ast[0].children[0].name == "server"


def test_format_nginx_directives_without_raw_args() -> None:
    directives = [
        NginxDirective(name="keepalive", args=("16",)),
        NginxDirective(
            name="add_header",
            args=("X-Frame-Options", "SAME ORIGIN"),
        ),
        NginxDirective(name="empty_block", children=()),
    ]
    rendered = format_nginx_directives(directives)
    assert rendered == (
        'keepalive 16;\nadd_header X-Frame-Options "SAME ORIGIN";\nempty_block {}'
    )


def test_load_nginx_config_expands_globs_reuses_snippets_and_prevents_cycles(
    tmp_path: Path,
) -> None:
    nginx_dir = tmp_path / "etc" / "nginx"
    conf_d = nginx_dir / "conf.d"
    sites_available = nginx_dir / "sites-available"
    sites_enabled = nginx_dir / "sites-enabled"
    snippets = nginx_dir / "snippets"
    for d in (conf_d, sites_available, sites_enabled, snippets):
        d.mkdir(parents=True)

    (nginx_dir / "nginx.conf").write_text(
        """\
http {
    include /etc/nginx/conf.d/*.conf;
    include sites-enabled/*;
    include /etc/nginx/modules-enabled/*.conf;
    include /usr/share/nginx/modules/*.conf;
}
""",
        encoding="utf-8",
    )
    (conf_d / "01-a.conf").write_text(
        "include /etc/nginx/conf.d/02-b.conf;\nkeepalive_timeout 30;\n",
        encoding="utf-8",
    )
    (conf_d / "02-b.conf").write_text(
        "include /etc/nginx/conf.d/01-a.conf;\nsendfile on;\n",
        encoding="utf-8",
    )
    (snippets / "tls.conf").write_text(
        "ssl_certificate /etc/ssl/site.crt;\nssl_certificate_key /etc/ssl/site.key;\n",
        encoding="utf-8",
    )
    site_a = sites_available / "a.conf"
    site_a.write_text(
        "server { server_name a.example; include snippets/tls.conf; }\n",
        encoding="utf-8",
    )
    site_b = sites_available / "b.conf"
    site_b.write_text(
        "server { server_name b.example; include snippets/tls.conf; }\n",
        encoding="utf-8",
    )
    (sites_enabled / "a.conf").symlink_to("/etc/nginx/sites-available/a.conf")
    (sites_enabled / "b.conf").symlink_to("/etc/nginx/sites-available/b.conf")

    outside = tmp_path / "usr" / "share" / "nginx" / "modules"
    outside.mkdir(parents=True)
    (outside / "mod.conf").write_text("load_module foo.so;\n", encoding="utf-8")

    # Also test escaping via .. is ignored.
    (conf_d / "03-escape.conf").write_text(
        "include ../../etc/passwd;\n", encoding="utf-8"
    )

    ast = load_nginx_config(
        SystemContext(tmp_path),
        skip_include=lambda p: "modules-enabled" in p,
    )
    assert len(ast) == 1
    http_children = ast[0].children
    assert http_children is not None

    servers = [d for d in http_children if d.name == "server"]
    assert len(servers) == 2
    for server in servers:
        assert server.children is not None
        assert any(c.name == "ssl_certificate" for c in server.children)

    assert any(d.name == "sendfile" for d in http_children)
    assert any(d.name == "keepalive_timeout" for d in http_children)
    assert any(
        d.name == "include" and "modules-enabled" in d.value for d in http_children
    )
    assert any(
        d.name == "include" and "/usr/share/nginx/modules" in d.value
        for d in http_children
    )
    assert not any(d.name == "load_module" for d in http_children)


def test_parse_nginx_listen_variants() -> None:
    assert parse_nginx_listen(("80",)) == NginxListen(addr="0.0.0.0", port=80)
    assert parse_nginx_listen(("80", "default_server")) == NginxListen(
        addr="0.0.0.0", port=80, default_server=True
    )
    assert parse_nginx_listen(("[::]:443", "ssl", "http2", "reuseport")) == NginxListen(
        addr="[::]", port=443, ssl=True, http2=True, reuseport=True
    )
    assert parse_nginx_listen(
        ("127.0.0.1:8080", "proxy_protocol", "backlog=512")
    ) == NginxListen(
        addr="127.0.0.1",
        port=8080,
        proxy_protocol=True,
        extra_parameters=("backlog=512",),
    )
    assert parse_nginx_listen(("unix:/run/nginx.sock",)) == NginxListen(
        addr="unix:/run/nginx.sock", port=None
    )
    assert parse_nginx_listen(("443", "quic", "reuseport")) == NginxListen(
        addr="0.0.0.0", port=443, quic=True, reuseport=True
    )
    assert parse_nginx_listen(("[::1]",)) == NginxListen(addr="[::1]", port=None)
    assert parse_nginx_listen(("*:8000",)) == NginxListen(addr="0.0.0.0", port=8000)
    assert parse_nginx_listen(("99999",)) is None
    assert parse_nginx_listen(("[::1",)) is None
    assert parse_nginx_listen(()) is None


def test_parse_nginx_upstream_server() -> None:
    assert parse_nginx_upstream_server(("127.0.0.1:8080",)) == ("127.0.0.1:8080", {})
    assert parse_nginx_upstream_server(
        ("backend1.example:8080", "weight=5", "max_fails=3", "fail_timeout=30s")
    ) == (
        "backend1.example:8080",
        {"weight": 5, "max_fails": 3, "fail_timeout": "30s"},
    )
    assert parse_nginx_upstream_server(("backup.example", "backup", "down")) == (
        "backup.example",
        {"backup": True, "down": True},
    )
    assert parse_nginx_upstream_server(()) is None
