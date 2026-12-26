from nix_scribe.lib.parsers.nginx import (
    NginxDirective,
    NginxListen,
    format_nginx_directive,
    format_nginx_directives,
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
