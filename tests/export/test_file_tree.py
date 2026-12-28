from pathlib import Path

import pytest

from nix_scribe.export.file_tree import FileTree
from nix_scribe.lib.asset import Asset


def test_file_tree_add_merge_and_idempotent_write(tmp_path: Path):
    tree = FileTree()
    tree.add("configuration.nix", "{ ... }: {}\n")
    tree.add("./modules/networking/networkmanager.nix", "{ ... }: {}\n")

    asset_text = Asset("packages.log", "report\n")
    asset_bin = Asset("splash.png", b"\x89PNG\r\n")
    tree.add_asset(asset_text)
    tree.add_asset(asset_bin, directory="modules/boot")

    other = FileTree({"modules/programs/git.nix": "{ ... }: {}\n"})
    tree.merge(other)

    assert len(tree) == 5
    assert Path("configuration.nix") in tree
    assert "modules/networking/networkmanager.nix" in tree
    assert tree["modules/boot/splash.png"] == b"\x89PNG\r\n"

    written_first = tree.write(tmp_path)
    written_second = tree.write(tmp_path)

    assert written_first == written_second
    assert (tmp_path / "configuration.nix").read_text() == "{ ... }: {}\n"
    assert (tmp_path / "packages.log").read_text() == "report\n"
    assert (tmp_path / "modules/boot/splash.png").read_bytes() == b"\x89PNG\r\n"
    assert (tmp_path / "modules/programs/git.nix").exists()


@pytest.mark.parametrize(
    "bad_path",
    [
        "/etc/passwd",
        "../outside.nix",
        "modules/../../escape.nix",
        "",
        ".",
    ],
)
def test_file_tree_rejects_invalid_paths(bad_path: str):
    tree = FileTree()
    with pytest.raises(ValueError):
        tree.add(bad_path, "nope")


def test_file_tree_add_asset_collision_behavior():
    tree = FileTree()
    first = Asset("demo.conf", "a = 1\n")
    same = Asset("demo.conf", "a = 1\n")
    different = Asset("demo.conf", "a = 2\n")

    assert tree.add_asset(first) == tree.add_asset(same)
    with pytest.raises(ValueError, match="collides"):
        tree.add_asset(different)
