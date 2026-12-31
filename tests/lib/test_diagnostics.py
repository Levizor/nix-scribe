from nix_scribe.lib.diagnostics import Diagnostics, Severity


def test_diagnostics_emit_and_filter():
    diags = Diagnostics()
    assert not diags
    assert len(diags) == 0
    assert not diags.has_warnings
    assert not diags.has_errors

    d_info = diags.info("demo.info", "informational note", path="/etc/demo")
    d_warn = diags.warn("demo.warn", "something skipped", hint="configure manually")
    d_err = diags.error("demo.err", "scanner crashed", source="services.broken")

    assert bool(diags)
    assert len(diags) == 3
    assert diags.items == (d_info, d_warn, d_err)
    assert list(diags) == [d_info, d_warn, d_err]
    assert diags.warnings == (d_warn,)
    assert diags.errors == (d_err,)
    assert diags.has_warnings is True
    assert diags.has_errors is True
    assert d_info.source == "nix-scribe"
    assert d_info.path == "/etc/demo"
    assert d_warn.hint == "configure manually"
    assert d_err.severity == Severity.ERROR


def test_diagnostics_for_source_shares_store_and_preserves_explicit_source():
    root = Diagnostics()
    scoped = root.for_source("networking.firewall")

    scoped.warn("firewall.raw", "raw nftables active")
    scoped.error("custom.err", "override source", source="custom.source")

    assert len(root) == 2
    assert root.items[0].source == "networking.firewall"
    assert root.items[1].source == "custom.source"
