from collections.abc import Callable
from pathlib import Path

import pytest

from nix_scribe.lib.context import SystemContext
from nix_scribe.lib.emitter import emit_config
from nix_scribe.scanners.services.nginx import nginx
from nix_scribe.tools.eval import NixEvalResult

UBUNTU_NGINX_CONF = """\
user www-data;
worker_processes auto;
pid /run/nginx.pid;
error_log /var/log/nginx/error.log;
include /etc/nginx/modules-enabled/*.conf;

events {
    worker_connections 768;
}

http {
    sendfile on;
    tcp_nopush on;
    types_hash_max_size 2048;
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    ssl_protocols TLSv1 TLSv1.1 TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers on;
    access_log /var/log/nginx/access.log;
    gzip on;
    include /etc/nginx/conf.d/*.conf;
    include /etc/nginx/sites-enabled/*;
}
"""

UBUNTU_DEFAULT_SITE = """\
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    root /var/www/html;
    index index.html index.htm index.nginx-debian.html;
    server_name _;
    location / {
        try_files $uri $uri/ =404;
    }
}
"""

FEDORA_NGINX_CONF = """\
user nginx;
worker_processes auto;
error_log /var/log/nginx/error.log notice;
pid /run/nginx.pid;
include /usr/share/nginx/modules/*.conf;

events {
    worker_connections 1024;
}

http {
    log_format main '$remote_addr - $remote_user [$time_local] "$request" '
                    '$status $body_bytes_sent';
    access_log /var/log/nginx/access.log main;
    sendfile on;
    types_hash_max_size 4096;
    include /etc/nginx/mime.types;
    default_type application/octet-stream;

    server {
        listen 80;
        listen [::]:80;
        server_name _;
        root /usr/share/nginx/html;
        include /etc/nginx/default.d/*.conf;
    }

    include /etc/nginx/conf.d/*.conf;
}
"""

ARCH_NGINX_CONF = """\
#user http;
worker_processes 1;
include modules.d/*.conf;

events {
    worker_connections 1024;
}

http {
    include mime.types;
    default_type application/octet-stream;
    sendfile on;
    keepalive_timeout 65;

    server {
        listen 80;
        server_name localhost;

        location / {
            root /usr/share/nginx/html;
            index index.html index.htm;
        }

        error_page 500 502 503 504 /50x.html;
        location = /50x.html {
            root /usr/share/nginx/html;
        }
    }
}
"""

COMPLEX_NGINX_CONF = """\
user customweb customgrp;
worker_processes 4;
pid /run/nginx.pid;
error_log /var/log/nginx/error.log;

events {
    worker_connections 2048;
    multi_accept on;
}

http {
    include /etc/nginx/mime.types;
    default_type application/octet-stream;
    client_max_body_size 50m;
    server_tokens off;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256;
    server_names_hash_bucket_size 64;
    server_names_hash_max_size 512;
    map_hash_bucket_size 64;
    map_hash_max_size 2048;
    types_hash_max_size 4096;

    map $http_upgrade $connection_upgrade {
        default upgrade;
        '' close;
    }

    upstream backend {
        server 127.0.0.1:8080 weight=5 max_fails=3 fail_timeout=30s;
        server 127.0.0.1:8081;
        server 127.0.0.1:8082 backup;
        keepalive 16;
    }

    include /etc/nginx/conf.d/*.conf;
    include /etc/nginx/sites-enabled/*;
}

stream {
    server {
        listen 127.0.0.1:53 udp reuseport;
        proxy_timeout 20s;
        proxy_pass 192.168.0.1:53535;
    }
}
"""

COMPLEX_SITE_SSL = """\
server {
    listen 80;
    listen 443 ssl default_server reuseport;
    listen [::]:443 ssl;
    listen 443 quic reuseport;
    http2 on;
    server_name app.example.com www.app.example.com;

    include snippets/tls.conf;
    ssl_trusted_certificate /etc/ssl/chain.pem;
    auth_basic "Restricted";
    auth_basic_user_file /etc/nginx/.htpasswd;

    root /srv/www/app;

    location / {
        try_files $uri $uri/ =404;
        index index.html;
    }

    location /api/ {
        proxy_pass http://backend;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        add_header X-Backend "yes";
    }

    location /static/ {
        alias /srv/static/;
    }

    location /wsgi/ {
        uwsgi_pass unix:/run/app.sock;
    }

    location = /health {
        return 200;
    }

    location /old {
        return 301 https://app.example.com$request_uri;
    }

    location /admin/ {
        auth_basic "Admin";
        auth_basic_user_file /etc/nginx/.admin-htpasswd;
        proxy_pass http://127.0.0.1:9000;
    }
}
"""

REJECT_SSL_SITE = """\
server {
    listen 443 ssl default_server;
    listen [::]:443 ssl;
    server_name _;
    ssl_reject_handshake on;
}
"""


def _enable_nginx_service(tmp_path: Path) -> None:
    unit = tmp_path / "usr" / "lib" / "systemd" / "system" / "nginx.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text("[Unit]\nDescription=nginx\n", encoding="utf-8")
    wants = tmp_path / "etc" / "systemd" / "system" / "multi-user.target.wants"
    wants.mkdir(parents=True, exist_ok=True)
    (wants / "nginx.service").symlink_to("/usr/lib/systemd/system/nginx.service")


def _write_file(tmp_path: Path, rel: str, content: str) -> Path:
    path = tmp_path / rel.lstrip("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_nginx_scanner_empty(tmp_path: Path) -> None:
    assert nginx.scan(SystemContext(tmp_path)) is None


def test_nginx_scanner_ubuntu_stock_skips_welcome_vhost_and_plumbing(
    tmp_path: Path,
) -> None:
    _enable_nginx_service(tmp_path)
    _write_file(tmp_path, "/etc/nginx/nginx.conf", UBUNTU_NGINX_CONF)
    _write_file(tmp_path, "/etc/nginx/sites-available/default", UBUNTU_DEFAULT_SITE)
    sites_enabled = tmp_path / "etc" / "nginx" / "sites-enabled"
    sites_enabled.mkdir(parents=True)
    (sites_enabled / "default").symlink_to("/etc/nginx/sites-available/default")

    mod = nginx.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.workerProcesses == "auto"
    assert mod.user is None
    assert mod.group is None
    assert mod.sslProtocols == "TLSv1 TLSv1.1 TLSv1.2 TLSv1.3"
    assert mod.typesHashMaxSize == 2048
    assert mod.eventsConfig == "worker_connections 768;"
    assert not mod.virtualHosts
    assert "mime.types" not in (mod.commonHttpConfig or "")
    assert "access_log" not in (mod.commonHttpConfig or "")
    assert mod.resolve_claims() == {"nginx"}


def test_nginx_scanner_fedora_and_arch_stock_vhosts(tmp_path: Path) -> None:
    fedora_root = tmp_path / "fedora"
    _write_file(fedora_root, "/etc/nginx/nginx.conf", FEDORA_NGINX_CONF)
    mod_f = nginx.scan(SystemContext(fedora_root))
    assert mod_f is not None
    assert mod_f.enable is True
    assert mod_f.user is None
    assert mod_f.typesHashMaxSize == 4096
    assert not mod_f.virtualHosts

    arch_root = tmp_path / "arch"
    _write_file(arch_root, "/etc/nginx/nginx.conf", ARCH_NGINX_CONF)
    mod_a = nginx.scan(SystemContext(arch_root))
    assert mod_a is not None
    assert mod_a.enable is True
    assert mod_a.workerProcesses == 1
    assert mod_a.user is None
    assert not mod_a.virtualHosts


def test_nginx_scanner_complex_config(tmp_path: Path) -> None:
    _enable_nginx_service(tmp_path)
    _write_file(tmp_path, "/etc/nginx/nginx.conf", COMPLEX_NGINX_CONF)
    _write_file(
        tmp_path,
        "/etc/nginx/snippets/tls.conf",
        "ssl_certificate /etc/ssl/app.crt;\nssl_certificate_key /etc/ssl/app.key;\n",
    )
    _write_file(tmp_path, "/etc/nginx/sites-available/app.conf", COMPLEX_SITE_SSL)
    _write_file(tmp_path, "/etc/nginx/conf.d/reject.conf", REJECT_SSL_SITE)
    sites_enabled = tmp_path / "etc" / "nginx" / "sites-enabled"
    sites_enabled.mkdir(parents=True)
    (sites_enabled / "app.conf").symlink_to("/etc/nginx/sites-available/app.conf")

    mod = nginx.scan(SystemContext(tmp_path))
    assert mod is not None
    assert mod.enable is True
    assert mod.user == "customweb"
    assert mod.group == "customgrp"
    assert mod.workerProcesses == 4
    assert mod.clientMaxBodySize == "50m"
    assert mod.serverTokens is False
    assert mod.sslProtocols == "TLSv1.2 TLSv1.3"
    assert mod.sslCiphers == [
        "ECDHE-ECDSA-AES128-GCM-SHA256",
        "ECDHE-RSA-AES128-GCM-SHA256",
    ]
    assert mod.serverNamesHashBucketSize == 64
    assert mod.serverNamesHashMaxSize == 512
    assert mod.mapHashBucketSize == 64
    assert mod.mapHashMaxSize == 2048
    assert mod.typesHashMaxSize == 4096
    assert (
        mod.streamConfig is not None
        and "proxy_pass 192.168.0.1:53535;" in mod.streamConfig
    )
    assert "$connection_upgrade" not in (mod.commonHttpConfig or "")

    assert "backend" in mod.upstreams
    backend = mod.upstreams["backend"]
    assert backend.servers["127.0.0.1:8080"] == {
        "weight": 5,
        "max_fails": 3,
        "fail_timeout": "30s",
    }
    assert backend.servers["127.0.0.1:8082"] == {"backup": True}
    assert backend.extraConfig == "keepalive 16;"

    app = mod.virtualHosts["app.example.com"]
    assert app.serverAliases == ["www.app.example.com"]
    assert app.addSSL is True
    assert app.onlySSL is None
    assert app.http2 is True
    assert app.quic is True
    assert app.reuseport is True
    assert app.default is True
    assert app.sslCertificate == "/etc/ssl/app.crt"
    assert app.sslCertificateKey == "/etc/ssl/app.key"
    assert app.sslTrustedCertificate == "/etc/ssl/chain.pem"
    assert app.basicAuthFile == "/etc/nginx/.htpasswd"
    assert app.root == "/srv/www/app"
    # Standalone quic line should not duplicate a bare 443 HTTP listener.
    assert len(app.listen) == 3

    api = app.locations["/api/"]
    assert api.proxyPass == "http://backend"
    assert api.proxyWebsockets is True
    assert api.extraConfig == 'add_header X-Backend "yes";'

    assert app.locations["/static/"].alias == "/srv/static/"
    assert app.locations["/wsgi/"].uwsgiPass == "unix:/run/app.sock"
    assert app.locations["= /health"].return_ == 200
    assert app.locations["/old"].return_ == "301 https://app.example.com$request_uri"
    assert app.locations["/admin/"].basicAuthFile == "/etc/nginx/.admin-htpasswd"

    reject = mod.virtualHosts["default"]
    assert reject.serverName == "_"
    assert reject.rejectSSL is True
    assert reject.addSSL is None
    assert reject.onlySSL is None

    cfg = emit_config(mod, source="services.nginx", prefix=mod.prefix)
    assert cfg.get(("services", "nginx", "enable")).value is True
    assert (
        cfg.get(
            (
                "services",
                "nginx",
                "virtualHosts",
                "app.example.com",
                "locations",
                "= /health",
                "return",
            )
        ).value
        == 200
    )
    assert (
        cfg.get(
            ("services", "nginx", "upstreams", "backend", "servers", "127.0.0.1:8081")
        )
        is not None
    )


def test_nginx_scanner_strips_ssl_listen_without_cert_pair(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "/etc/nginx/nginx.conf",
        """\
http {
    server {
        listen 443 ssl;
        server_name broken.example;
        ssl_certificate /etc/ssl/only-cert.crt;
        location / {
            root /srv/site;
            alias /srv/other;
            proxy_pass http://127.0.0.1:3000;
            uwsgi_pass unix:/run/app.sock;
        }
    }
}
""",
    )
    mod = nginx.scan(SystemContext(tmp_path))
    assert mod is not None
    vh = mod.virtualHosts["broken.example"]
    assert vh.addSSL is None
    assert vh.onlySSL is None
    assert vh.sslCertificate is None
    assert vh.listen[0].ssl is None

    loc = vh.locations["/"]
    assert loc.root == "/srv/site"
    assert loc.alias is None
    assert loc.proxyPass == "http://127.0.0.1:3000"
    assert loc.uwsgiPass is None


def test_nginx_scanner_only_ssl_and_dropin_fallback(tmp_path: Path) -> None:
    _write_file(
        tmp_path,
        "/etc/nginx/conf.d/onlyssl.conf",
        """\
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name secure.example;
    ssl_certificate /etc/ssl/s.crt;
    ssl_certificate_key /etc/ssl/s.key;
    http2 off;
    location / {
        proxy_pass http://127.0.0.1:5000;
    }
}
""",
    )
    mod = nginx.scan(SystemContext(tmp_path))
    assert mod is not None
    vh = mod.virtualHosts["secure.example"]
    assert vh.onlySSL is True
    assert vh.addSSL is None
    assert vh.http2 is False


@pytest.mark.nix_eval
def test_nginx_complex_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _enable_nginx_service(tmp_path)
    _write_file(tmp_path, "/etc/nginx/nginx.conf", COMPLEX_NGINX_CONF)
    _write_file(
        tmp_path,
        "/etc/nginx/snippets/tls.conf",
        "ssl_certificate /etc/ssl/app.crt;\nssl_certificate_key /etc/ssl/app.key;\n",
    )
    _write_file(tmp_path, "/etc/nginx/sites-available/app.conf", COMPLEX_SITE_SSL)
    _write_file(tmp_path, "/etc/nginx/conf.d/reject.conf", REJECT_SSL_SITE)
    sites_enabled = tmp_path / "etc" / "nginx" / "sites-enabled"
    sites_enabled.mkdir(parents=True)
    (sites_enabled / "app.conf").symlink_to("/etc/nginx/sites-available/app.conf")

    mod = nginx.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr


@pytest.mark.nix_eval
def test_nginx_only_ssl_and_ubuntu_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    _write_file(tmp_path, "/etc/nginx/nginx.conf", UBUNTU_NGINX_CONF)
    _write_file(
        tmp_path,
        "/etc/nginx/conf.d/onlyssl.conf",
        """\
server {
    listen 443 ssl;
    server_name secure.example;
    ssl_certificate /etc/ssl/s.crt;
    ssl_certificate_key /etc/ssl/s.key;
    location / {
        proxy_pass http://127.0.0.1:5000;
    }
}
""",
    )
    mod = nginx.scan(SystemContext(tmp_path))
    assert mod is not None
    result = assert_nix_evaluates(mod)
    assert result.ok, result.stderr
