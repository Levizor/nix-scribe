from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from io import StringIO
from pathlib import Path
from typing import Any

import pytest
from rich.console import Console
from typer.testing import CliRunner

from nix_scribe.cli.main import app
from nix_scribe.cli.ui import print_summary
from nix_scribe.export import (
    ClassicExporter,
    DefaultsMode,
    ExportOptions,
    NixRenderer,
    OptionRecord,
    SecretsHandlerRegistry,
    SystemConfiguration,
    UnknownSecretsHandlerError,
    apply_secrets_handler,
    filter_defaults,
    get_secrets_handler,
    list_secrets_handlers,
    nix_annotated,
    nix_raw,
    register_secrets_handler,
    unregister_secrets_handler,
)
from nix_scribe.export.secrets import REDACTED_COMMENT
from nix_scribe.lib.asset import Asset
from nix_scribe.lib.emitter import emit_config
from nix_scribe.lib.nix_module import UNSET, NixModule, option
from nix_scribe.lib.registry import Scanner
from nix_scribe.nixscribe import NixScribe
from nix_scribe.scanners.users.groups import groups as groups_module
from nix_scribe.scanners.users.users import SHADOW_HASH_WARNING, users_module
from nix_scribe.tools.eval import NixEvalResult

FAKE_HASH = "$6$saltsalt$supersecrethashvalue123456"

MOCK_PASSWD = """root:x:0:0:root:/root:/bin/bash
alice:x:1000:1000:Alice,,,:/home/alice:/bin/bash
"""

MOCK_GROUP = """root:x:0:
alice:x:1000:
wheel:x:10:alice
"""

MOCK_SHADOW = f"""root:*:19000:0:99999:7:::
alice:{FAKE_HASH}:19000:0:99999:7:::
"""


def _write_mock_users_root(root: Path) -> None:
    etc = root / "etc"
    etc.mkdir(parents=True, exist_ok=True)
    (etc / "passwd").write_text(MOCK_PASSWD, encoding="utf-8")
    (etc / "group").write_text(MOCK_GROUP, encoding="utf-8")
    (etc / "shadow").write_text(MOCK_SHADOW, encoding="utf-8")


def test_emitter_propagates_secret_flag_to_leaves() -> None:
    class Creds(NixModule):
        password: str = option()
        token: str = option()

    class DemoMod(NixModule, prefix="services.demo"):
        apiKey: str = option(secret=True)
        creds: Creds = option(secret=True)
        secrets: dict[str, Any] = option(secret=True)
        enabled: bool = option()

    mod = DemoMod(
        apiKey="secret-key",
        creds=Creds(password="pw", token="tok"),
        secrets={"nested": {"psk": "wifi-psk"}},
        enabled=True,
    )
    cfg = emit_config(mod)

    for path in (
        ("services", "demo", "apiKey"),
        ("services", "demo", "creds", "password"),
        ("services", "demo", "creds", "token"),
        ("services", "demo", "secrets", "nested", "psk"),
    ):
        rec = cfg.get(path)
        assert rec is not None and rec.secret is True

    enabled_rec = cfg.get(("services", "demo", "enabled"))
    assert enabled_rec is not None and enabled_rec.secret is False

    plain = SystemConfiguration()
    plain.set_option(("services", "demo", "apiKey"), "secret-key", source="a")
    plain.merge(cfg)
    merged_rec = plain.get(("services", "demo", "apiKey"))
    assert merged_rec is not None and merged_rec.secret is True

    direct = SystemConfiguration()
    direct.add_record(
        OptionRecord(
            path=("services", "demo", "token"),
            value="abc",
            source="a",
            secret=True,
        )
    )
    direct.set_option(("services", "demo", "token"), "abc", source="b")
    direct_rec = direct.get(("services", "demo", "token"))
    assert direct_rec is not None and direct_rec.secret is True


def test_builtin_secrets_handlers() -> None:
    cfg = SystemConfiguration()
    cfg.sources["users.users"] = "Users"
    cfg.sources["services.only_secret"] = "Only secret"
    cfg.sources["services.with_asset"] = "With asset"

    cfg.set_option(
        ("users", "users", "alice", "isNormalUser"),
        True,
        source="users.users",
    )
    cfg.set_option(
        ("users", "users", "alice", "hashedPassword"),
        FAKE_HASH,
        comment=SHADOW_HASH_WARNING,
        arguments={"pkgs"},
        source="users.users",
        nix_default=FAKE_HASH,
        secret=True,
    )
    cfg.set_option(
        ("users", "users", "alice", "hashedPassword"),
        "$6$other$rejectedsecret",
        source="other.scanner",
    )
    cfg.set_option(
        ("services", "only_secret", "token"),
        "tok-1",
        source="services.only_secret",
        secret=True,
    )
    secret_asset = Asset("secret.key", "private-key-material")
    shared_asset = Asset("note.txt", "ok")
    cfg.set_option(
        ("services", "with_asset", "keyFile"),
        secret_asset,
        source="services.with_asset",
        secret=True,
    )
    cfg.add_asset(secret_asset, source="services.with_asset")
    cfg.add_asset(shared_asset, source="services.with_asset")

    # redact (default) wipes value, conflicts, arguments, nix_default, and secret-only assets.
    redacted, r_matched = apply_secrets_handler(cfg)
    assert len(r_matched) == 3
    pw_rec = redacted.get(("users", "users", "alice", "hashedPassword"))
    assert pw_rec is not None
    assert pw_rec.redacted is True
    assert pw_rec.secret is True
    assert pw_rec.value is None
    assert pw_rec.conflicts == ()
    assert pw_rec.arguments == frozenset()
    assert pw_rec.nix_default is UNSET
    assert pw_rec.comment == REDACTED_COMMENT
    assert "users.users" in redacted.sources
    assert "services.only_secret" in redacted.sources
    assert "pkgs" not in redacted.all_arguments()
    assert secret_asset not in redacted.all_assets()
    assert shared_asset in redacted.all_assets()

    folded_nix = NixRenderer().render_configuration(redacted)
    assert FAKE_HASH not in folded_nix
    assert "rejectedsecret" not in folded_nix
    assert f"# hashedPassword = <redacted>; ({REDACTED_COMMENT})" in folded_nix

    flat_nix = NixRenderer(ExportOptions(flat=True)).render_configuration(redacted)
    assert FAKE_HASH not in flat_nix
    assert (
        f"# users.users.alice.hashedPassword = <redacted>; ({REDACTED_COMMENT})"
        in flat_nix
    )

    no_comment_nix = NixRenderer(
        ExportOptions(include_comments=False)
    ).render_configuration(redacted)
    assert FAKE_HASH not in no_comment_nix
    assert "hashedPassword" not in no_comment_nix

    # strip drops secret options, secret-only assets, and empty sources.
    stripped, s_matched = apply_secrets_handler(cfg, "strip")
    assert len(s_matched) == 3
    assert ("users", "users", "alice", "hashedPassword") not in stripped
    assert ("users", "users", "alice", "isNormalUser") in stripped
    assert "users.users" in stripped.sources
    assert "services.only_secret" not in stripped.sources
    assert "services.with_asset" in stripped.sources
    assert secret_asset not in stripped.all_assets()
    assert shared_asset in stripped.all_assets()

    # include keeps raw values, assets, and scanner warning comments intact.
    included, i_matched = apply_secrets_handler(cfg, "include")
    assert included is cfg
    assert len(i_matched) == 3
    inc_rec = included.get(("users", "users", "alice", "hashedPassword"))
    assert inc_rec is not None
    assert inc_rec.value == FAKE_HASH
    assert inc_rec.comment == SHADOW_HASH_WARNING
    assert secret_asset in included.all_assets()


def test_secrets_handler_registry_and_custom_sops_style_handler(
    tmp_path: Path,
) -> None:
    reg = SecretsHandlerRegistry()
    assert reg.names() == []
    with pytest.raises(UnknownSecretsHandlerError, match="Unknown secrets handler"):
        reg.get("missing")

    global_names = {h.name for h in list_secrets_handlers()}
    assert {"redact", "strip", "include"} <= global_names

    class MockSopsHandler:
        name = "sopsNix"
        description = "Rewrite secret options to sops-nix secret paths"

        def handle(
            self, config: SystemConfiguration
        ) -> tuple[SystemConfiguration, list[OptionRecord]]:
            matched = [r for r in config.options.values() if r.secret]
            kept: list[OptionRecord] = []
            extra: list[OptionRecord] = []
            secret_lines: list[str] = []

            for rec in config.options.values():
                if not rec.secret:
                    kept.append(rec)
                    continue
                secret_name = "_".join(rec.path)
                secret_lines.append(f"{secret_name}: {rec.value}")
                if rec.path[-1] == "hashedPassword":
                    kept.append(
                        replace(
                            rec,
                            path=(*rec.path[:-1], "hashedPasswordFile"),
                            value=nix_raw(f'config.sops.secrets."{secret_name}".path'),
                            comment=None,
                            arguments=rec.arguments | frozenset({"config"}),
                            conflicts=(),
                            nix_default=UNSET,
                            secret=False,
                        )
                    )
                    extra.append(
                        OptionRecord(
                            path=("sops", "secrets", secret_name, "neededForUsers"),
                            value=True,
                            source="sops-nix",
                        )
                    )

            out = config._subset_from_records([*kept, *extra], config.assets)
            out.sources["sops-nix"] = "Extracted secrets"
            out.add_asset(
                Asset("secrets.yaml", "\n".join(secret_lines) + "\n"),
                source="sops-nix",
            )
            return out, matched

    handler = MockSopsHandler()
    register_secrets_handler(handler)
    try:
        assert get_secrets_handler("sopsNix") is handler
        root = tmp_path / "root"
        _write_mock_users_root(root)

        # Verify mixed-case handler names work directly via CLI --secrets.
        out_dir = tmp_path / "out"
        cli_res = CliRunner().invoke(
            app,
            [
                str(root),
                "-o",
                str(out_dir),
                "--only",
                "users.users",
                "--secrets",
                "sopsNix",
                "--no-log-file",
                "--confirm",
                "-v",
                "0",
            ],
        )
        assert cli_res.exit_code == 0, cli_res.output
        nix_text = (out_dir / "configuration.nix").read_text(encoding="utf-8")
        assert FAKE_HASH not in nix_text
        assert (
            'hashedPasswordFile = config.sops.secrets."users_users_alice_hashedPassword".path;'
            in nix_text
        )
        assert "neededForUsers = true;" in nix_text
        assert FAKE_HASH in (out_dir / "secrets.yaml").read_text(encoding="utf-8")

        scribe = NixScribe(
            scanners={"users.users": users_module},
            root_path=root,
            secrets_handler="sopsNix",
        )
        cfg = scribe.scan()
        assert "config" in cfg.all_arguments()
        tree = ClassicExporter().export(cfg, ExportOptions())
        secrets_yaml = tree.get("secrets.yaml")
        assert isinstance(secrets_yaml, str) and FAKE_HASH in secrets_yaml
    finally:
        unregister_secrets_handler("sopsNix")

    assert "sopsNix" not in {h.name for h in list_secrets_handlers()}


def test_filter_defaults_comment_preserves_secret_and_logs_never_leak(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class DemoMod(NixModule, prefix="services.demo"):
        password: str = option(nix_default="default-secret-pw", secret=True)

    demo_scanner = Scanner("services.demo")

    @demo_scanner.scanner()
    def scan_demo() -> DemoMod:
        return DemoMod(password="default-secret-pw")

    for mode in (DefaultsMode.KEEP_ENABLE, DefaultsMode.COMMENT):
        caplog.clear()
        with caplog.at_level(logging.DEBUG):
            scribe = NixScribe(
                scanners={"services.demo": demo_scanner},
                root_path=tmp_path,
                defaults_mode=mode,
            )
            cfg = scribe.scan()
        assert "default-secret-pw" not in caplog.text
        if mode == DefaultsMode.COMMENT:
            rec = cfg.get(("services", "demo", "password"))
            assert rec is not None and rec.secret is True and rec.redacted is True
        else:
            assert ("services", "demo", "password") not in cfg

    cfg = SystemConfiguration()
    cfg.set_option(
        ("services", "demo", "password"),
        "default-pw",
        source="services.demo",
        nix_default="default-pw",
        secret=True,
    )
    commented, matched = filter_defaults(cfg, mode=DefaultsMode.COMMENT)
    assert len(matched) == 1
    rec = commented.get(("services", "demo", "password"))
    assert rec is not None and rec.secret is True and rec.redacted is False


def test_secret_conflict_warning_never_logs_rejected_value(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class DemoMod(NixModule, prefix="services.demo"):
        token: str = option(secret=True)

    scanner_a = Scanner("services.demo_a")
    scanner_b = Scanner("services.demo_b")

    @scanner_a.scanner()
    def scan_a() -> DemoMod:
        return DemoMod(token="first-secret-value")

    @scanner_b.scanner()
    def scan_b() -> DemoMod:
        return DemoMod(token="second-rejected-secret")

    with caplog.at_level(logging.DEBUG):
        scribe = NixScribe(
            scanners={"services.demo_a": scanner_a, "services.demo_b": scanner_b},
            root_path=tmp_path,
        )
        cfg = scribe.scan()

    assert "first-secret-value" not in caplog.text
    assert "second-rejected-secret" not in caplog.text
    assert "rejected <redacted>" in caplog.text
    rec = cfg.get(("services", "demo", "token"))
    assert rec is not None and rec.redacted is True and rec.conflicts == ()


def test_redacted_only_attrset_omits_empty_bindings_when_no_comment() -> None:
    cfg = SystemConfiguration()
    cfg.sources["services.auth"] = "Auth"
    cfg.set_option(
        ("services", "auth", "nested", "password"),
        "pw",
        source="services.auth",
        secret=True,
    )
    cfg.set_option(
        ("services", "auth", "nested", "token"),
        "tok",
        source="services.auth",
        secret=True,
    )
    redacted, _ = apply_secrets_handler(cfg, "redact")
    rendered = NixRenderer(ExportOptions(include_comments=False)).render_configuration(
        redacted
    )
    assert "nested" not in rendered
    assert "services" not in rendered
    assert rendered.strip() == "{}"


def test_nixscribe_users_secrets_handlers_and_strip_cleanup(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _write_mock_users_root(tmp_path)
    scanners = {"users.users": users_module}

    with caplog.at_level(logging.DEBUG):
        scribe_redact = NixScribe(scanners=scanners, root_path=tmp_path)
        assert scribe_redact.secrets_handler.name == "redact"
        cfg_redact = scribe_redact.scan()
    assert len(scribe_redact.matched_secrets) == 1
    assert FAKE_HASH not in caplog.text
    rendered_redact = NixRenderer().render_configuration(cfg_redact)
    assert FAKE_HASH not in rendered_redact
    assert "<redacted>" in rendered_redact

    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        scribe_strip = NixScribe(
            scanners=scanners, root_path=tmp_path, secrets_handler="strip"
        )
        cfg_strip = scribe_strip.scan()
    assert len(scribe_strip.matched_secrets) == 1
    assert FAKE_HASH not in caplog.text
    assert ("users", "users", "alice", "hashedPassword") not in cfg_strip
    assert ("users", "users", "alice", "isNormalUser") in cfg_strip

    caplog.clear()
    with caplog.at_level(logging.DEBUG):
        scribe_include = NixScribe(
            scanners=scanners, root_path=tmp_path, secrets_handler="include"
        )
        cfg_include = scribe_include.scan()
    assert len(scribe_include.matched_secrets) == 1
    assert FAKE_HASH not in caplog.text
    rendered_include = NixRenderer().render_configuration(cfg_include)
    assert f'hashedPassword = "{FAKE_HASH}";' in rendered_include
    assert f"# {SHADOW_HASH_WARNING}" in rendered_include

    # Stripping the sole option of a scanner clears it from configured_scanners.
    class SecretOnly(NixModule, prefix="services.secret_only"):
        key: str = option(secret=True)

    secret_scanner = Scanner("services.secret_only")

    @secret_scanner.scanner()
    def scan_secret() -> SecretOnly:
        return SecretOnly(key="only-secret")

    scribe_empty = NixScribe(
        scanners={"services.secret_only": secret_scanner},
        root_path=tmp_path,
        secrets_handler="strip",
    )
    empty_cfg = scribe_empty.scan()
    assert not empty_cfg.options
    assert scribe_empty.configured_scanners == []
    assert scribe_empty.skipped_scanners == ["services.secret_only"]


def test_print_summary_reports_secrets_handlers(tmp_path: Path) -> None:
    scribe = NixScribe(scanners={}, root_path=tmp_path)

    for handler_name, expected in (
        ("redact", "1 secret redacted (use --secrets include to include)"),
        ("strip", "1 secret omitted (use --secrets include to include)"),
        (
            "include",
            "Warning: 1 secret included in output — do not commit publicly",
        ),
        ("sopsNix", "1 secret handled by 'sopsNix'"),
    ):
        buf = StringIO()
        console = Console(file=buf, width=200, force_terminal=False, color_system=None)
        print_summary(
            console,
            context=scribe.context,
            configured=["users.users"],
            skipped=[],
            total_duration=0.1,
            output_path=tmp_path,
            secrets_count=1,
            secrets_handler=handler_name,
        )
        assert expected in buf.getvalue()


def test_cli_secrets_flag_modes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    _write_mock_users_root(root)
    runner = CliRunner()

    bad_res = runner.invoke(
        app,
        [
            str(root),
            "-o",
            str(tmp_path / "bad"),
            "--only",
            "users.users",
            "--secrets",
            "bogus",
            "--confirm",
        ],
    )
    assert bad_res.exit_code != 0
    assert "Unknown secrets handler" in bad_res.output

    redact_dir = tmp_path / "redact"
    res_redact = runner.invoke(
        app,
        [
            str(root),
            "-o",
            str(redact_dir),
            "--only",
            "users.users",
            "--confirm",
            "-v",
            "2",
        ],
    )
    assert res_redact.exit_code == 0, res_redact.output
    redact_nix = (redact_dir / "configuration.nix").read_text(encoding="utf-8")
    redact_log = (redact_dir / "nix-scribe.log").read_text(encoding="utf-8")
    assert FAKE_HASH not in redact_nix
    assert FAKE_HASH not in redact_log
    assert f"# hashedPassword = <redacted>; ({REDACTED_COMMENT})" in redact_nix

    flat_dir = tmp_path / "flat"
    res_flat = runner.invoke(
        app,
        [
            str(root),
            "-o",
            str(flat_dir),
            "--only",
            "users.users",
            "--flat",
            "--no-log-file",
            "--confirm",
            "-v",
            "0",
        ],
    )
    assert res_flat.exit_code == 0, res_flat.output
    flat_nix = (flat_dir / "configuration.nix").read_text(encoding="utf-8")
    assert FAKE_HASH not in flat_nix
    assert f"# users.users.alice.hashedPassword = <redacted>; ({REDACTED_COMMENT})" in (
        flat_nix
    )

    no_comment_dir = tmp_path / "no-comment"
    res_no_comment = runner.invoke(
        app,
        [
            str(root),
            "-o",
            str(no_comment_dir),
            "--only",
            "users.users",
            "--no-comment",
            "--no-log-file",
            "--confirm",
            "-v",
            "0",
        ],
    )
    assert res_no_comment.exit_code == 0, res_no_comment.output
    no_comment_nix = (no_comment_dir / "configuration.nix").read_text(encoding="utf-8")
    assert FAKE_HASH not in no_comment_nix
    assert "hashedPassword" not in no_comment_nix

    strip_dir = tmp_path / "strip"
    res_strip = runner.invoke(
        app,
        [
            str(root),
            "-o",
            str(strip_dir),
            "--only",
            "users.users",
            "--secrets",
            "strip",
            "--no-log-file",
            "--confirm",
            "-v",
            "0",
        ],
    )
    assert res_strip.exit_code == 0, res_strip.output
    strip_nix = (strip_dir / "configuration.nix").read_text(encoding="utf-8")
    assert FAKE_HASH not in strip_nix
    assert "hashedPassword" not in strip_nix
    assert "isNormalUser = true;" in strip_nix

    include_dir = tmp_path / "include"
    res_include = runner.invoke(
        app,
        [
            str(root),
            "-o",
            str(include_dir),
            "--only",
            "users.users",
            "--secrets",
            "include",
            "--confirm",
            "-v",
            "2",
        ],
    )
    assert res_include.exit_code == 0, res_include.output
    include_nix = (include_dir / "configuration.nix").read_text(encoding="utf-8")
    include_log = (include_dir / "nix-scribe.log").read_text(encoding="utf-8")
    assert f'hashedPassword = "{FAKE_HASH}";' in include_nix
    assert f"# {SHADOW_HASH_WARNING}" in include_nix
    assert FAKE_HASH not in include_log


def test_annotated_secret_still_redacts_cleanly() -> None:
    class DemoMod(NixModule, prefix="services.demo"):
        secret: str = option(secret=True)

    cfg = emit_config(
        DemoMod(secret=nix_annotated("top-secret", comment="do not commit"))
    )
    redacted, matched = apply_secrets_handler(cfg, "redact")
    assert len(matched) == 1
    rec = redacted.get(("services", "demo", "secret"))
    assert rec is not None and rec.redacted is True and rec.value is None
    rendered = NixRenderer().render_configuration(redacted)
    assert "top-secret" not in rendered
    assert "do not commit" not in rendered
    assert f"# services.demo.secret = <redacted>; ({REDACTED_COMMENT})" in rendered


@pytest.mark.nix_eval
def test_redacted_users_evaluates_against_nixos(
    tmp_path: Path,
    assert_nix_evaluates: Callable[..., NixEvalResult],
) -> None:
    root = tmp_path / "root"
    _write_mock_users_root(root)
    scribe = NixScribe(
        scanners={"users.users": users_module, "users.groups": groups_module},
        root_path=root,
        secrets_handler="redact",
    )
    cfg = scribe.scan()

    folded_path = tmp_path / "folded.nix"
    folded_path.write_text(NixRenderer().render_configuration(cfg), encoding="utf-8")
    assert assert_nix_evaluates(folded_path).ok

    flat_path = tmp_path / "flat.nix"
    flat_path.write_text(
        NixRenderer(ExportOptions(flat=True)).render_configuration(cfg),
        encoding="utf-8",
    )
    assert assert_nix_evaluates(flat_path).ok
