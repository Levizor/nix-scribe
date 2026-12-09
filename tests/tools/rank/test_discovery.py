from __future__ import annotations

from typing import Any

from nix_scribe.tools.rank.discovery import (
    enumerate_candidates,
    extract_package_name,
    get_implemented_prefixes,
)


def test_extract_package_name_variants() -> None:
    assert (
        extract_package_name(
            {"default": {"_type": "literalExpression", "text": "pkgs.cups"}}
        )
        == "cups"
    )
    assert (
        extract_package_name(
            {"defaultText": {"_type": "literalExpression", "text": "pkgs.bluez"}}
        )
        == "bluez"
    )
    assert (
        extract_package_name(
            {"default": {"_type": "literalExpression", "text": "pkgs.xorg.xorgserver"}}
        )
        == "xorgserver"
    )
    assert (
        extract_package_name(
            {
                "default": {
                    "_type": "literalExpression",
                    "text": "pkgs.xwayland.override { enableDebug = false; }",
                }
            }
        )
        == "xwayland"
    )
    assert extract_package_name({"default": "not-a-pkg"}) is None
    assert extract_package_name(None) is None


def test_get_implemented_prefixes_finds_builtin_contracts() -> None:
    implemented = get_implemented_prefixes()
    assert "services.openssh" in implemented
    assert "programs.git" in implemented
    assert "networking.networkmanager" in implemented


def test_enumerate_candidates_filters_and_annotates() -> None:
    sample_options: dict[str, dict[str, Any]] = {
        "services.printing.enable": {"type": "boolean"},
        "services.printing.package": {
            "default": {"_type": "literalExpression", "text": "pkgs.cups"},
            "type": "package",
        },
        "services.printing.drivers": {"type": "list of package"},
        "hardware.bluetooth.enable": {"type": "boolean"},
        "hardware.bluetooth.package": {
            "default": {"_type": "literalExpression", "text": "pkgs.bluez"},
            "type": "package",
        },
        "hardware.bluetooth.settings": {"type": "attribute set"},
        "hardware.bluetooth.settings.General.Enable": {"type": "string"},
        "services.chrony.enable": {"type": "boolean"},
        "services.chrony.servers": {"type": "list of string"},
        # Should be ignored: excluded, wildcard, internal, readOnly, wrong category, nested sub-feature
        "services.openssh.enable": {"type": "boolean"},
        "services.foo.<name>.enable": {"type": "boolean"},
        "services.hidden.enable": {"type": "boolean", "internal": True},
        "services.ro.enable": {"type": "boolean", "readOnly": True},
        "services.suricata.settings.logging.outputs.file.enable": {"type": "boolean"},
        "programs.demo.systemd.enable": {"type": "boolean"},
        "boot.plymouth.enable": {"type": "boolean"},
    }

    candidates = enumerate_candidates(
        sample_options,
        categories=("services", "hardware"),
        excluded_prefixes={"services.openssh"},
    )
    by_prefix = {c.prefix: c for c in candidates}

    assert set(by_prefix.keys()) == {
        "hardware.bluetooth",
        "services.chrony",
        "services.printing",
    }

    printing = by_prefix["services.printing"]
    assert printing.package_name == "cups"
    assert printing.package_source == "package_option"
    assert printing.option_count == 3
    assert printing.has_settings is False

    bt = by_prefix["hardware.bluetooth"]
    assert bt.package_name == "bluez"
    assert bt.package_source == "package_option"
    assert bt.option_count == 4
    assert bt.has_settings is True

    chrony = by_prefix["services.chrony"]
    assert chrony.package_name == "chrony"
    assert chrony.package_source == "leaf_name"
    assert chrony.option_count == 2
    assert chrony.has_settings is False
