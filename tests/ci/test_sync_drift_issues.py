import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from github import GithubException

from tests.meta.test_nixpkgs_contracts import _MetaReportCollector

SCRIPT_PATH = (
    Path(__file__).resolve().parents[2] / ".github" / "scripts" / "sync_drift_issues.py"
)


def _load_sync_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sync_drift_issues", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sync_mod = _load_sync_module()


class FakeGitHubClient:
    def __init__(self, issues: list | None = None) -> None:
        self.ensured_labels: list[str] = []
        self.issues: list = list(issues or [])
        self.comments: dict[int, list[str]] = {}
        self.closed: list[int] = []
        self.created_calls: list[dict] = []
        self.updated_calls: list[dict] = []
        self._next_number = max((i.number for i in self.issues), default=0) + 1

    def ensure_label(self, name: str, color: str, description: str) -> None:
        if name not in self.ensured_labels:
            self.ensured_labels.append(name)

    def list_open_issues(self, label: str) -> list:
        return [issue for issue in self.issues if label in issue.labels]

    def create_issue(self, title: str, body: str, labels: list[str]):
        issue = sync_mod.GitHubIssue(
            number=self._next_number,
            title=title,
            body=body,
            labels=list(labels),
        )
        self._next_number += 1
        self.issues.append(issue)
        self.created_calls.append({"title": title, "body": body, "labels": labels})
        return issue

    def update_issue(self, number: int, *, body: str, labels: list[str]) -> None:
        for idx, issue in enumerate(self.issues):
            if issue.number == number:
                self.issues[idx] = sync_mod.GitHubIssue(
                    number=issue.number,
                    title=issue.title,
                    body=body,
                    labels=list(labels),
                )
                break
        self.updated_calls.append({"number": number, "body": body, "labels": labels})

    def add_comment(self, number: int, body: str) -> None:
        self.comments.setdefault(number, []).append(body)

    def close_issue(self, number: int, comment: str) -> None:
        self.add_comment(number, comment)
        self.closed.append(number)
        self.issues = [issue for issue in self.issues if issue.number != number]


def _failure(
    contract_id: str,
    *,
    options: list[str] | None = None,
    packages: list[str] | None = None,
    defaults: list[str] | None = None,
):
    return sync_mod.ContractFailure(
        contract_id=contract_id,
        class_name=contract_id.split(".")[-1].title(),
        source_file=f"src/nix_scribe/modules/nixos/{contract_id.replace('.', '/')}.py",
        missing_options=list(options or []),
        missing_packages=list(packages or []),
        default_mismatches=list(defaults or []),
    )


def test_missing_or_empty_report_skips_api_calls(tmp_path: Path) -> None:
    missing_path = tmp_path / "does-not-exist.json"
    assert sync_mod.load_report(missing_path) is None

    empty_report = sync_mod.MetaReport(channel="nixos-unstable", passed=[], failed=[])
    client = FakeGitHubClient()
    summary = sync_mod.sync_drift_issues(
        empty_report,
        client,
        run_url="https://example.invalid/run/1",
        today="2026-12-25",
    )
    assert summary.skipped is True
    assert client.ensured_labels == []
    assert client.created_calls == []
    assert client.updated_calls == []
    assert client.closed == []


def test_creates_per_module_issue_with_exact_kind_labels() -> None:
    report = sync_mod.MetaReport(
        channel="nixos-unstable",
        passed=["programs.direnv"],
        failed=[
            _failure(
                "services.xserver.windowManager.qtile",
                packages=["python313Packages.qtile"],
            ),
            _failure(
                "programs.foo",
                options=["programs.foo.oldOpt"],
                defaults=[
                    "programs.foo.bar: contract declares True, nixpkgs default is False"
                ],
            ),
        ],
    )
    client = FakeGitHubClient()
    summary = sync_mod.sync_drift_issues(
        report,
        client,
        run_url="https://example.invalid/run/1",
        repo_url="https://github.com/Levizor/nix-scribe",
        today="2026-12-25",
    )
    assert summary.created == [
        "programs.foo",
        "services.xserver.windowManager.qtile",
    ]
    assert summary.created_batch == 0
    assert len(client.created_calls) == 2

    foo_call = client.created_calls[0]
    assert set(foo_call["labels"]) == {
        "nixpkgs-drift",
        "drift:options",
        "drift:defaults",
    }
    assert foo_call["title"] == "drift(programs.foo): nixpkgs module validation failed"
    assert "<!-- meta-contract: programs.foo -->" in foo_call["body"]

    qtile_call = client.created_calls[1]
    assert set(qtile_call["labels"]) == {"nixpkgs-drift", "drift:packages"}
    assert (
        "- **Module:** [`src/nix_scribe/modules/nixos/services/xserver/windowManager/qtile.py`]"
        "(https://github.com/Levizor/nix-scribe/blob/main/src/nix_scribe/modules/nixos/services/xserver/windowManager/qtile.py)"
        in qtile_call["body"]
    )
    assert (
        "<!-- meta-contract: services.xserver.windowManager.qtile -->"
        in qtile_call["body"]
    )


def test_unchanged_failure_updates_body_silently_without_comment() -> None:
    failure = _failure("services.qtile", packages=["python313Packages.qtile"])
    client = FakeGitHubClient()
    report = sync_mod.MetaReport(channel="nixos-unstable", passed=[], failed=[failure])

    sync_mod.sync_drift_issues(
        report, client, run_url="https://example.invalid/run/1", today="2026-12-25"
    )
    assert len(client.created_calls) == 1

    summary = sync_mod.sync_drift_issues(
        report, client, run_url="https://example.invalid/run/2", today="2026-12-26"
    )
    assert summary.created == []
    assert summary.updated_silent == [1]
    assert summary.updated_commented == []
    assert client.comments == {}
    assert "Last seen:** 2026-12-26" in client.issues[0].body


def test_changed_failure_preserves_human_labels_and_posts_comment() -> None:
    initial = _failure("programs.foo", packages=["foo-old"])
    client = FakeGitHubClient()
    sync_mod.sync_drift_issues(
        sync_mod.MetaReport(channel="nixos-unstable", passed=[], failed=[initial]),
        client,
        run_url="https://example.invalid/run/1",
        today="2026-12-25",
    )
    # Simulate a maintainer adding a custom triage label.
    issue = client.issues[0]
    client.issues[0] = sync_mod.GitHubIssue(
        number=issue.number,
        title=issue.title,
        body=issue.body,
        labels=[*issue.labels, "help wanted"],
    )

    changed = _failure("programs.foo", options=["programs.foo.renamed"])
    summary = sync_mod.sync_drift_issues(
        sync_mod.MetaReport(channel="nixos-unstable", passed=[], failed=[changed]),
        client,
        run_url="https://example.invalid/run/2",
        today="2026-12-26",
    )
    assert summary.updated_commented == [1]
    assert set(client.issues[0].labels) == {
        "help wanted",
        "nixpkgs-drift",
        "drift:options",
    }
    assert len(client.comments[1]) == 1
    assert "updated" in client.comments[1][0].lower()


def test_passing_module_closes_issue_and_unevaluated_stays_open() -> None:
    client = FakeGitHubClient()
    sync_mod.sync_drift_issues(
        sync_mod.MetaReport(
            channel="nixos-unstable",
            passed=[],
            failed=[
                _failure("programs.fixed", packages=["old"]),
                _failure("programs.skipped", options=["programs.skipped.opt"]),
            ],
        ),
        client,
        run_url="https://example.invalid/run/1",
        today="2026-12-25",
    )

    summary = sync_mod.sync_drift_issues(
        sync_mod.MetaReport(
            channel="nixos-unstable",
            passed=["programs.fixed"],
            failed=[],
        ),
        client,
        run_url="https://example.invalid/run/2",
        today="2026-12-26",
    )
    assert summary.closed == [1]
    assert [issue.number for issue in client.issues] == [2]
    assert "passed" in client.comments[1][0].lower()


def test_burst_guard_creates_single_batch_issue_for_new_failures_only() -> None:
    client = FakeGitHubClient()
    sync_mod.sync_drift_issues(
        sync_mod.MetaReport(
            channel="nixos-unstable",
            passed=[],
            failed=[_failure("programs.existing", packages=["old"])],
        ),
        client,
        run_url="https://example.invalid/run/1",
        today="2026-12-25",
    )

    new_failures = [
        _failure(f"programs.pkg{idx}", packages=[f"python313Packages.pkg{idx}"])
        for idx in range(5)
    ] + [_failure("programs.opt0", options=["programs.opt0.moved"])]

    summary = sync_mod.sync_drift_issues(
        sync_mod.MetaReport(
            channel="nixos-unstable",
            passed=[],
            failed=[_failure("programs.existing", packages=["old"]), *new_failures],
        ),
        client,
        run_url="https://example.invalid/run/2",
        repo_url="https://github.com/Levizor/nix-scribe",
        today="2026-12-26",
        burst_threshold=5,
    )
    assert summary.created == []
    assert summary.created_batch == 6
    assert len(client.issues) == 2

    batch = client.issues[1]
    assert batch.title == "drift(batch): 6 nixpkgs modules failed (2026-12-26)"
    assert (
        "Module: [`src/nix_scribe/modules/nixos/programs/opt0.py`]"
        "(https://github.com/Levizor/nix-scribe/blob/main/src/nix_scribe/modules/nixos/programs/opt0.py)"
        in batch.body
    )
    assert set(batch.labels) == {
        "nixpkgs-drift",
        "drift:batch",
        "drift:options",
        "drift:packages",
    }
    assert "<!-- meta-batch:" in batch.body


def test_batch_issue_silent_update_partial_progress_and_autoclose() -> None:
    failures = [
        _failure(f"programs.mod{idx}", packages=[f"pkg{idx}"]) for idx in range(6)
    ]
    client = FakeGitHubClient()
    sync_mod.sync_drift_issues(
        sync_mod.MetaReport(channel="nixos-unstable", passed=[], failed=failures),
        client,
        run_url="https://example.invalid/run/1",
        today="2026-12-25",
        burst_threshold=5,
    )
    assert len(client.issues) == 1

    # Unchanged rerun updates silently without commenting or creating a new batch.
    unchanged = sync_mod.sync_drift_issues(
        sync_mod.MetaReport(channel="nixos-unstable", passed=[], failed=failures),
        client,
        run_url="https://example.invalid/run/2",
        today="2026-12-26",
        burst_threshold=5,
    )
    assert unchanged.updated_silent == [1]
    assert unchanged.updated_commented == []
    assert client.comments == {}

    # Partial resolution checks off resolved items and posts one delta comment.
    partial = sync_mod.sync_drift_issues(
        sync_mod.MetaReport(
            channel="nixos-unstable",
            passed=["programs.mod0", "programs.mod1"],
            failed=failures[2:],
        ),
        client,
        run_url="https://example.invalid/run/3",
        today="2026-12-27",
        burst_threshold=5,
    )
    assert partial.updated_commented == [1]
    assert "- [x] `programs.mod0`" in client.issues[0].body
    assert "- [ ] `programs.mod2`" in client.issues[0].body
    assert "2 resolved, 4 still failing" in client.comments[1][0]

    # Full resolution closes the batch issue.
    resolved = sync_mod.sync_drift_issues(
        sync_mod.MetaReport(
            channel="nixos-unstable",
            passed=[f.contract_id for f in failures],
            failed=[],
        ),
        client,
        run_url="https://example.invalid/run/4",
        today="2026-12-28",
        burst_threshold=5,
    )
    assert resolved.closed == [1]
    assert client.issues == []


def test_pygithub_client_list_open_issues_filters_pull_requests() -> None:
    comments: list[str] = []
    edits: list[dict] = []

    open_issue = SimpleNamespace(
        number=10,
        title="drift(programs.foo): failed",
        body="<!-- meta-contract: programs.foo -->",
        labels=[SimpleNamespace(name="nixpkgs-drift")],
        pull_request=None,
        create_comment=comments.append,
        edit=lambda **kwargs: edits.append(kwargs),
    )
    pr_item = SimpleNamespace(
        number=11,
        title="PR mentioning drift",
        body="",
        labels=[SimpleNamespace(name="nixpkgs-drift")],
        pull_request=SimpleNamespace(url="https://api.github.com/repos/o/r/pulls/11"),
    )
    fake_repo = SimpleNamespace(
        get_issues=lambda state, labels: [open_issue, pr_item],
        get_issue=lambda number: open_issue if number == 10 else None,
    )

    client = sync_mod.PyGithubClient("owner/repo", "token", _repo=fake_repo)
    issues = client.list_open_issues("nixpkgs-drift")
    assert [issue.number for issue in issues] == [10]
    assert issues[0].labels == ["nixpkgs-drift"]

    client.close_issue(10, "resolved")
    assert comments == ["resolved"]
    assert edits == [{"state": "closed"}]


def test_pygithub_client_ensure_label_ignores_already_exists() -> None:
    def raise_already_exists(**kwargs):
        raise GithubException(
            422,
            {"errors": [{"code": "already_exists"}]},
        )

    def raise_server_error(**kwargs):
        raise GithubException(500, {"message": "boom"})

    client_exists = sync_mod.PyGithubClient(
        "owner/repo",
        "token",
        _repo=SimpleNamespace(create_label=raise_already_exists),
    )
    client_exists.ensure_label("nixpkgs-drift", "d93f0b", "desc")

    client_error = sync_mod.PyGithubClient(
        "owner/repo",
        "token",
        _repo=SimpleNamespace(create_label=raise_server_error),
    )
    with pytest.raises(GithubException):
        client_error.ensure_label("nixpkgs-drift", "d93f0b", "desc")


def test_format_source_link_falls_back_to_plain_backticks() -> None:
    assert (
        sync_mod._format_source_link(
            "src/nix_scribe/modules/nixos/programs/foo.py",
            repo_url="",
            ref="main",
        )
        == "`src/nix_scribe/modules/nixos/programs/foo.py`"
    )
    assert (
        sync_mod._format_source_link(
            "nix_scribe.modules.nixos.programs.foo",
            repo_url="https://github.com/Levizor/nix-scribe",
            ref="main",
        )
        == "`nix_scribe.modules.nixos.programs.foo`"
    )
    assert (
        sync_mod._format_source_link(
            "/abs/path/foo.py",
            repo_url="https://github.com/Levizor/nix-scribe",
            ref="main",
        )
        == "`/abs/path/foo.py`"
    )


def test_meta_report_collector_writes_sorted_json(tmp_path: Path) -> None:
    report_path = tmp_path / "nested" / "meta-report.json"
    collector = _MetaReportCollector(channel="nixos-unstable", report_path=report_path)
    collector.passed.extend(["programs.zsh", "programs.bash", "programs.bash"])
    collector.failed.extend(
        [
            {
                "contract_id": "services.qtile",
                "class_name": "Qtile",
                "source_file": "src/nix_scribe/modules/nixos/services/xserver/windowManager/qtile.py",
                "missing_options": [],
                "missing_packages": ["python313Packages.qtile"],
                "default_mismatches": [],
            },
            {
                "contract_id": "programs.alpha",
                "class_name": "Alpha",
                "source_file": "src/nix_scribe/modules/nixos/programs/alpha.py",
                "missing_options": ["programs.alpha.enable"],
                "missing_packages": [],
                "default_mismatches": [],
            },
        ]
    )
    collector.write()

    data = json.loads(report_path.read_text(encoding="utf-8"))
    assert data["channel"] == "nixos-unstable"
    assert data["passed"] == ["programs.bash", "programs.zsh"]
    assert [item["contract_id"] for item in data["failed"]] == [
        "programs.alpha",
        "services.qtile",
    ]
