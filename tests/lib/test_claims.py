from dataclasses import dataclass

import pytest

from nix_scribe.lib.claims import Claim, ClaimRegistry, PackageClaim
from nix_scribe.lib.nix_module import NixModule, option
from nix_scribe.lib.state import ScanState


@dataclass(frozen=True, slots=True)
class DummyPortClaim(Claim):
    proto: str
    port: int


@dataclass(frozen=True, slots=True)
class DummyKeyClaim(Claim):
    key: str


def test_claim_registry_add_and_query_by_type():
    registry = ClaimRegistry()
    assert not registry
    assert len(registry) == 0

    tcp_22 = DummyPortClaim("tcp", 22)
    udp_5353 = DummyPortClaim("udp", 5353)
    ip_fwd = DummyKeyClaim("net.ipv4.ip_forward")

    registry.add(tcp_22, by="services.openssh")
    registry.add(tcp_22, by="services.ssh")
    registry.add(udp_5353, by="services.avahi")
    registry.add(ip_fwd, by="virtualisation.docker")

    assert bool(registry)
    assert len(registry) == 3
    assert registry.of_type(DummyPortClaim) == frozenset({tcp_22, udp_5353})
    assert registry.of_type(DummyKeyClaim) == frozenset({ip_fwd})
    assert registry.is_claimed(tcp_22)
    assert not registry.is_claimed(DummyPortClaim("tcp", 80))
    assert registry.claimed_by(tcp_22) == frozenset(
        {"services.openssh", "services.ssh"}
    )
    assert registry.claimed_by(DummyPortClaim("tcp", 80)) == frozenset()


def test_claim_registry_remove_by():
    registry = ClaimRegistry()
    shared = DummyPortClaim("tcp", 80)
    exclusive = DummyKeyClaim("only.a")

    registry.add(shared, exclusive, by="mod.a")
    registry.add(shared, by="mod.b")

    registry.remove_by("mod.a")
    assert not registry.is_claimed(exclusive)
    assert registry.is_claimed(shared)
    assert registry.claimed_by(shared) == frozenset({"mod.b"})

    registry.remove_by("mod.b")
    assert not registry


def test_claim_registry_clear():
    registry = ClaimRegistry()
    claim = DummyKeyClaim("k")
    registry.add(claim, by="mod.a")
    assert len(registry) == 1

    registry.clear()
    assert len(registry) == 0
    assert not registry
    assert not registry.is_claimed(claim)
    assert registry.of_type(DummyKeyClaim) == frozenset()


def test_claim_registry_rejects_non_claim():
    registry = ClaimRegistry()
    with pytest.raises(TypeError, match="Expected Claim instance"):
        registry.add("not-a-claim", by="mod.a")  # type: ignore[arg-type]


def test_scan_state_defaults_and_results_view():
    class Base(NixModule):
        enable: bool = option()

    class Sample(Base, prefix="services.sample"):
        settings: dict[str, str] = option()

    class Other(Base, prefix="services.other"):
        pass

    state = ScanState()
    assert isinstance(state.claims, ClaimRegistry)
    assert len(state.results) == 0
    assert state.get(Sample) is None
    assert state.of_type(Base) == ()
    assert state.has(Sample) is False

    sample = Sample(enable=True, settings={"k": "v"})
    other = Other(enable=True)
    state.record_result("services.sample", sample)
    state.record_result("services.other", other)

    assert state.get(Sample) is sample
    assert state.has(Sample) is True
    assert state.of_type(Base) == (sample, other)
    assert state.results["services.sample"] is sample

    with pytest.raises(TypeError):
        state.results["third"] = None  # type: ignore[index]
    with pytest.raises(AttributeError, match="read-only"):
        state.get(Sample).enable = False  # type: ignore[union-attr]
    with pytest.raises(TypeError):
        state.get(Sample).settings["k"] = "changed"  # type: ignore[index,union-attr]


def test_scan_state_custom_initial_values():
    class Sample(NixModule, prefix="services.sample"):
        enable: bool = option()

    class Unnamed(NixModule):
        enable: bool = option()

    registry = ClaimRegistry()
    claim = DummyKeyClaim("a")
    registry.add(claim, by="mod.a")
    sample = Sample(enable=True)

    state = ScanState(claims=registry, results={"services.sample": sample})
    assert state.claims is registry
    assert state.claims.is_claimed(claim)
    assert state.get(Sample) is sample
    assert sample.is_frozen is True

    first = Unnamed(enable=True)
    second = Unnamed(enable=False)
    from_iter = ScanState(results=[first, second])
    assert from_iter.get(Unnamed) is first
    assert from_iter.of_type(Unnamed) == (first, second)
    assert first.is_frozen is True
    assert second.is_frozen is True


def test_package_claim_equality_and_registry():
    git_a = PackageClaim("git")
    git_b = PackageClaim("git")
    curl = PackageClaim("curl")

    assert git_a == git_b
    assert hash(git_a) == hash(git_b)
    assert git_a != curl

    registry = ClaimRegistry()
    registry.add(git_a, by="programs.git")
    registry.add(git_b, by="services.gitolite")

    assert registry.of_type(PackageClaim) == frozenset({git_a})
    assert registry.is_claimed(PackageClaim("git"))
    assert registry.claimed_by(PackageClaim("git")) == frozenset(
        {"programs.git", "services.gitolite"}
    )
