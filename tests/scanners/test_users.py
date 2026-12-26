from pathlib import Path

from nix_scribe.export import NixRenderer, nix_annotated, nix_raw
from nix_scribe.lib.context import SystemContext
from nix_scribe.modules.nixos.users.users import Users
from nix_scribe.scanners.users.users import SHADOW_HASH_WARNING, users_module

MOCK_PASSWD = """root:x:0:0:root:/root:/bin/bash
alice:x:1000:1000:Alice,,,:/home/alice:/bin/bash
bob:x:1001:1001::/home/bob:/usr/bin/zsh
nixbld1:x:30001:30000:Nix build user 1,,,:/var/empty:/run/current-system/sw/bin/nologin
"""

MOCK_GROUP = """root:x:0:
alice:x:1000:
bob:x:1001:
users:x:100:
wheel:x:10:alice,bob
"""

MOCK_SHADOW = """root:*:19000:0:99999:7:::
alice:$6$hash:19000:0:99999:7:::
bob:!:19000:0:99999:7:::
"""


def test_users_scanner_empty(tmp_path):
    context = SystemContext(tmp_path)
    assert users_module.scan(context) is None


def test_users_scanner(tmp_path):
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/passwd").write_text(MOCK_PASSWD)
    (tmp_path / "etc/group").write_text(MOCK_GROUP)
    (tmp_path / "etc/shadow").write_text(MOCK_SHADOW)

    context = SystemContext(tmp_path)
    mod = users_module.scan(context)

    assert isinstance(mod, Users)
    assert "alice" in mod.users
    assert "bob" in mod.users
    assert "root" not in mod.users
    assert "nixbld1" not in mod.users

    alice = mod.users["alice"]
    assert alice.isNormalUser is True
    assert alice.uid == 1000
    assert alice.description == "Alice"
    assert alice.group == "alice"
    assert "wheel" in alice.extraGroups
    assert alice.hashedPassword == nix_annotated("$6$hash", comment=SHADOW_HASH_WARNING)

    bob = mod.users["bob"]
    assert bob.description is None
    assert bob.shell == nix_raw("pkgs.zsh")
    assert bob.hashedPassword is None

    cfg = mod.to_config()
    assert "pkgs" in cfg.all_arguments()
    assert cfg.get(("users", "users", "alice", "isNormalUser")).value is True
    assert cfg.get(("users", "users", "alice", "uid")).value == 1000
    assert cfg.get(("users", "users", "alice", "description")).value == "Alice"
    assert cfg.get(("users", "users", "alice", "extraGroups")).value == ["wheel"]
    hashed_pw_rec = cfg.get(("users", "users", "alice", "hashedPassword"))
    assert hashed_pw_rec is not None
    assert hashed_pw_rec.value == "$6$hash"
    assert hashed_pw_rec.comment == SHADOW_HASH_WARNING
    assert hashed_pw_rec.secret is True
    assert ("users", "users", "bob", "description") not in cfg

    rendered = NixRenderer().render_configuration(cfg)
    assert f"# {SHADOW_HASH_WARNING}" in rendered
    assert 'hashedPassword = "$6$hash";' in rendered


def test_users_scanner_omits_default_subid_ranges(tmp_path):
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/passwd").write_text(MOCK_PASSWD)
    (tmp_path / "etc/subuid").write_text("alice:100000:65536\nbob:165536:65536\n")
    (tmp_path / "etc/subgid").write_text("alice:100000:65536\nbob:165536:65536\n")

    mod = users_module.scan(SystemContext(tmp_path))

    assert isinstance(mod, Users)
    assert mod.users["alice"].subUidRanges == []
    assert mod.users["alice"].subGidRanges == []
    assert mod.users["bob"].subUidRanges == []
    assert mod.users["bob"].subGidRanges == []

    cfg = mod.to_config()
    assert ("users", "users", "alice", "subUidRanges") not in cfg
    assert ("users", "users", "alice", "subGidRanges") not in cfg
    assert ("users", "users", "bob", "subUidRanges") not in cfg
    assert ("users", "users", "bob", "subGidRanges") not in cfg


def test_users_scanner_emits_custom_subid_ranges(tmp_path):
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/passwd").write_text(
        "alice:x:1000:1000:Alice,,,:/home/alice:/bin/bash\n"
        "bob:x:1001:1001:Bob,,,:/home/bob:/bin/bash\n"
        "carol:x:1002:1002:Carol,,,:/home/carol:/bin/bash\n"
    )
    (tmp_path / "etc/subuid").write_text(
        "alice:100000:65536\nalice:200000:65536\nbob:100000:131072\ncarol:50000:65536\n"
    )
    (tmp_path / "etc/subgid").write_text(
        "alice:100000:65536\nalice:200000:65536\nbob:100000:131072\ncarol:50000:65536\n"
    )

    mod = users_module.scan(SystemContext(tmp_path))

    assert isinstance(mod, Users)
    assert len(mod.users["alice"].subUidRanges) == 2
    assert len(mod.users["alice"].subGidRanges) == 2
    assert len(mod.users["bob"].subUidRanges) == 1
    assert mod.users["bob"].subUidRanges[0].count == 131072
    assert len(mod.users["carol"].subUidRanges) == 1
    assert mod.users["carol"].subUidRanges[0].startUid == 50000

    cfg = mod.to_config()
    assert cfg.get(("users", "users", "alice", "subUidRanges")).value == [
        {"startUid": 100000, "count": 65536},
        {"startUid": 200000, "count": 65536},
    ]
    assert cfg.get(("users", "users", "bob", "subGidRanges")).value == [
        {"startGid": 100000, "count": 131072},
    ]
    assert cfg.get(("users", "users", "carol", "subUidRanges")).value == [
        {"startUid": 50000, "count": 65536},
    ]


def test_users_skips_corrupted_authorized_keys(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "passwd").write_text(
        "alice:x:1000:1000:Alice,,,:/home/alice:/bin/bash\n"
        "bob:x:1001:1001:Bob,,,:/home/bob:/bin/bash\n"
    )
    alice_ssh = tmp_path / "home" / "alice" / ".ssh"
    alice_ssh.mkdir(parents=True)
    (alice_ssh / "authorized_keys").write_bytes(b"\xff\xfeinvalid-utf8\x80")

    bob_ssh = tmp_path / "home" / "bob" / ".ssh"
    bob_ssh.mkdir(parents=True)
    (bob_ssh / "authorized_keys").write_text("ssh-ed25519 AAAAC3 bob@host\n")

    mod = users_module.scan(SystemContext(tmp_path))

    assert isinstance(mod, Users)
    assert set(mod.users.keys()) == {"alice", "bob"}
    assert mod.users["alice"].authorized_keys == []
    assert mod.users["bob"].authorized_keys == ["ssh-ed25519 AAAAC3 bob@host"]
