import pytest

from nix_scribe.lib.nix_fragment import (
    NixFragment,
    NixOptionDocument,
    NixValue,
    OptionCollisionError,
)
from nix_scribe.lib.nix_writer import raw
from nix_scribe.lib.nixfile import NixFile


@pytest.fixture()
def file():
    return NixFile("configuration.nix")


def test_file_writing(file: NixFile):
    file.description = "Generated with nix-scribe test"

    file.imports = [raw("./hardware-configuration.nix")]

    firewall = NixFragment(
        name="networking/firewall",
        description="sets up firewall options",
        options={
            "networking.firewall.enable": NixValue(True),
            "networking.firewall.settings": NixValue(
                {
                    "something": True,
                    "something.nothing": "Hello",
                }
            ),
        },
    )

    file.add_fragment(firewall)

    assert (
        file.gettext()
        == """\
# Generated with nix-scribe test
{

  imports = [
    ./hardware-configuration.nix
  ];

  # --- networking/firewall: sets up firewall options ---
  networking.firewall.enable = true;

  networking.firewall.settings.something = true;
  networking.firewall.settings.something.nothing = "Hello";

}"""
    )
    file.add_fragment(
        NixFragment(
            name="networkmanager",
            description="NetworkManager configuration",
            options={
                "networking.networkmanager": NixValue(
                    {
                        "enable": True,
                        "plugins": [raw("pkgs.networkmanager-openvpn")],
                    }
                )
            },
            arguments={"pkgs"},
        )
    )

    assert (
        file.gettext()
        == """\
# Generated with nix-scribe test
{pkgs, ...}:
{

  imports = [
    ./hardware-configuration.nix
  ];

  # --- networking/firewall: sets up firewall options ---
  networking.firewall.enable = true;

  networking.firewall.settings.something = true;
  networking.firewall.settings.something.nothing = "Hello";

  # --- networkmanager: NetworkManager configuration ---
  networking.networkmanager.enable = true;
  networking.networkmanager.plugins = [
    pkgs.networkmanager-openvpn
  ];

}"""
    )


def test_flag_collision_without_and_with_existing_comment():
    doc = NixOptionDocument()
    doc.add_option("networking.hostName", NixValue("alpha"))
    with pytest.raises(OptionCollisionError):
        doc.add_option("networking.hostName", NixValue("beta"))
    doc.flag_collision("networking.hostName", "beta", "other")
    assert (
        doc._index["networking.hostName"].inline_comment
        == "FIXME: Conflict! 'other' attempted to set 'beta'"
    )

    doc.add_option("networking.enableIPv6", NixValue(True, comment="from sysctl"))
    doc.flag_collision("networking.enableIPv6", False, "other")
    assert (
        doc._index["networking.enableIPv6"].inline_comment
        == "FIXME: Conflict! 'other' attempted to set 'False' | from sysctl"
    )
