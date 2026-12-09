---
name: container-snapshot-testing
description: Provision extracted Linux container rootfs snapshots under ./test-root/ via nix/testing.nix apps and run end-to-end nix-scribe scans and nix-scribe-eval checks against real Ubuntu, Fedora, and Arch filesystems. Use when validating scanners, package managers, or exporters against real distro snapshots rather than unit tests.
---

# Container Snapshot Testing (`./test-root/`)

Use this skill for occasional end-to-end verification against real extracted distro filesystems (Ubuntu, Fedora, Arch, etc.). This is **not** required for every module unit test — use `tmp_path` + `pytest -m nix_eval` for routine per-module checks, and use container snapshots when verifying full-system scans, package manager detection, real distro quirks, or exporter output.

Requires `podman` or `docker` in `PATH` when provisioning new snapshots.

## 1. Check Existing Snapshots First

Before creating a new container, check whether a usable rootfs already exists under `./test-root/`:

```bash
ls -la ./test-root/
```

Reuse existing snapshots whenever possible instead of rebuilding containers unnecessarily.

## 2. Provision a Container Snapshot (`setup-test-root`)

`nix/testing.nix` exposes flake apps for creating and exporting container rootfs snapshots into `./test-root/<image-slug>`:

```bash
# Ubuntu (preset for --image ubuntu:latest)
nix run .#setup-test-ubuntu -- --packages "curl openssh-server chrony"

# Fedora
nix run .#setup-test-root -- --image fedora:latest --packages "curl openssh-server chrony"

# Arch Linux
nix run .#setup-test-root -- --image archlinux:latest --packages "curl openssh chrony"

# Custom target directory and clean rebuild
nix run .#setup-test-root -- --image ubuntu:latest --target ./test-root/ubuntu-chrony --packages "chrony" --clean
```

### Options for `setup-test-root`
- `-i, --image IMAGE` — base container image (default: `ubuntu:latest`)
- `-t, --target DIR` — destination rootfs directory (default: `./test-root/<image-slug>`)
- `-p, --packages PKGS` — space-separated packages to install inside the container (supports `apt-get`, `dnf`, `pacman`, `apk`, `zypper`)
- `-c, --clean` — remove an existing target directory before exporting (strictly restricted to `./test-root/*` or `/tmp/*`)

## 3. Run `nix-scribe` Against a Snapshot

### Fast Dev Iteration (Recommended — Uses Live Editable Code)
Inside the devShell, invoke `nix-scribe` directly so uncommitted Python edits take effect immediately without rebuilding the Nix package:

```bash
nix-scribe ./test-root/ubuntu -o /tmp/ubuntu-config --confirm
nix-scribe ./test-root/fedora -o /tmp/fedora-config --confirm --format flake
nix-scribe ./test-root/archlinux -o /tmp/arch-config --confirm --format flake-parts
```

### End-to-End Flake App (`test-system` / `test-ubuntu`)
Provision (if missing) and run the packaged `nix-scribe` derivation in one command:

```bash
# Ubuntu preset
nix run .#test-ubuntu -- --packages "curl fastfetch" -o /tmp/ubuntu-config

# Any distro (extra trailing flags are forwarded to nix-scribe)
nix run .#test-system -- --image fedora:latest --packages "curl chrony" -o /tmp/fedora-config --format classic --flat
```

> Note: `test-system` runs `self'.packages.default`, which reflects the Nix-built package rather than unstaged working-tree edits.

## 4. Validate the Generated NixOS Config

Run `nix-scribe-eval` on the exported directory to verify syntax, option types, assets, and NixOS assertions without building derivations:

```bash
nix-scribe-eval /tmp/ubuntu-config
nix-scribe-eval /tmp/fedora-config --syntax-only
```

Clean up temporary output directories under `/tmp/` when finished, and never commit `./test-root/` snapshots or generated output directories to git.
