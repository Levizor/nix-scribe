#!/usr/bin/env python3
"""Synchronize GitHub drift issues from nixpkgs contract metatest JSON reports.

Uses only the Python standard library so CI can run it without installing extra
dependencies. Maintains one labeled issue per failing module, collapses bursts
above ``burst_threshold`` simultaneous new failures into a single batch issue,
silently refreshes unchanged reports, and auto-closes issues when contracts pass.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

DRIFT_LABEL = "nixpkgs-drift"
BATCH_LABEL = "drift:batch"
KIND_LABELS: dict[str, tuple[str, str, str]] = {
    "options": (
        "drift:options",
        "fbca04",
        "Contract declares NixOS options missing in upstream nixpkgs",
    ),
    "packages": (
        "drift:packages",
        "c5def5",
        "Contract claims nixpkgs packages missing in upstream nixpkgs",
    ),
    "defaults": (
        "drift:defaults",
        "e99695",
        "Contract nix_default values differ from upstream nixpkgs",
    ),
}
LABEL_SPECS: dict[str, tuple[str, str]] = {
    DRIFT_LABEL: (
        "d93f0b",
        "Upstream nixpkgs option, package, or default drift detected by metatests",
    ),
    BATCH_LABEL: (
        "5319e7",
        "Grouped batch of multiple simultaneous nixpkgs contract failures",
    ),
    **{name: (color, desc) for name, color, desc in KIND_LABELS.values()},
}
MANAGED_LABELS = frozenset(LABEL_SPECS)

_CONTRACT_MARKER_RE = re.compile(r"<!--\s*meta-contract:\s*([^\s>]+)\s*-->")
_BATCH_MARKER_RE = re.compile(r"<!--\s*meta-batch:\s*([^>]*?)\s*-->")
_FINGERPRINT_MARKER_RE = re.compile(r"<!--\s*drift-fingerprint:\s*([0-9a-f]+)\s*-->")


@dataclass(frozen=True)
class ContractFailure:
    contract_id: str
    class_name: str
    source_file: str
    missing_options: list[str]
    missing_packages: list[str]
    default_mismatches: list[str]

    def kind_labels(self) -> list[str]:
        labels: list[str] = []
        if self.missing_options:
            labels.append(KIND_LABELS["options"][0])
        if self.missing_packages:
            labels.append(KIND_LABELS["packages"][0])
        if self.default_mismatches:
            labels.append(KIND_LABELS["defaults"][0])
        return labels

    def payload(self) -> dict[str, list[str]]:
        return {
            "missing_options": sorted(self.missing_options),
            "missing_packages": sorted(self.missing_packages),
            "default_mismatches": sorted(self.default_mismatches),
        }

    def fingerprint(self) -> str:
        canonical = json.dumps(self.payload(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def short_summary(self) -> str:
        parts: list[str] = []
        if self.missing_options:
            parts.append(f"{len(self.missing_options)} missing option(s)")
        if self.missing_packages:
            parts.append(f"{len(self.missing_packages)} missing package(s)")
        if self.default_mismatches:
            parts.append(f"{len(self.default_mismatches)} default mismatch(es)")
        return ", ".join(parts) if parts else "validation failed"


@dataclass(frozen=True)
class MetaReport:
    channel: str
    passed: list[str]
    failed: list[ContractFailure]


@dataclass(frozen=True)
class GitHubIssue:
    number: int
    title: str
    body: str
    labels: list[str]


@dataclass
class SyncSummary:
    skipped: bool = False
    created: list[str] = field(default_factory=list)
    created_batch: int = 0
    updated_silent: list[int] = field(default_factory=list)
    updated_commented: list[int] = field(default_factory=list)
    closed: list[int] = field(default_factory=list)


class GitHubClient(Protocol):
    def ensure_label(self, name: str, color: str, description: str) -> None: ...

    def list_open_issues(self, label: str) -> list[GitHubIssue]: ...

    def create_issue(self, title: str, body: str, labels: list[str]) -> GitHubIssue: ...

    def update_issue(self, number: int, *, body: str, labels: list[str]) -> None: ...

    def add_comment(self, number: int, body: str) -> None: ...

    def close_issue(self, number: int, comment: str) -> None: ...


class RestGitHubClient:
    """Minimal GitHub REST API v3 client using urllib."""

    def __init__(
        self,
        repo: str,
        token: str,
        *,
        api_base: str = "https://api.github.com",
    ) -> None:
        self.repo = repo
        self.token = token
        self.api_base = api_base.rstrip("/")

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.api_base}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "nix-scribe-drift-sync",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else None

    def ensure_label(self, name: str, color: str, description: str) -> None:
        try:
            self._request(
                "POST",
                f"/repos/{self.repo}/labels",
                {"name": name, "color": color, "description": description},
            )
        except urllib.error.HTTPError as exc:
            if exc.code != 422:
                raise
            body = exc.read().decode("utf-8", errors="replace")
            if "already_exists" not in body:
                raise

    def list_open_issues(self, label: str) -> list[GitHubIssue]:
        issues: list[GitHubIssue] = []
        encoded_label = urllib.parse.quote(label, safe="")
        page = 1
        while True:
            path = (
                f"/repos/{self.repo}/issues"
                f"?state=open&labels={encoded_label}&per_page=100&page={page}"
            )
            items = self._request("GET", path)
            if not isinstance(items, list):
                break
            for item in items:
                if "pull_request" in item:
                    continue
                issues.append(
                    GitHubIssue(
                        number=int(item["number"]),
                        title=str(item.get("title", "")),
                        body=str(item.get("body") or ""),
                        labels=[str(lbl["name"]) for lbl in item.get("labels", [])],
                    )
                )
            if len(items) < 100:
                break
            page += 1
        return issues

    def create_issue(self, title: str, body: str, labels: list[str]) -> GitHubIssue:
        item = self._request(
            "POST",
            f"/repos/{self.repo}/issues",
            {"title": title, "body": body, "labels": labels},
        )
        return GitHubIssue(
            number=int(item["number"]),
            title=str(item.get("title", title)),
            body=str(item.get("body") or body),
            labels=[str(lbl["name"]) for lbl in item.get("labels", [])],
        )

    def update_issue(self, number: int, *, body: str, labels: list[str]) -> None:
        self._request(
            "PATCH",
            f"/repos/{self.repo}/issues/{number}",
            {"body": body, "labels": labels},
        )

    def add_comment(self, number: int, body: str) -> None:
        self._request(
            "POST",
            f"/repos/{self.repo}/issues/{number}/comments",
            {"body": body},
        )

    def close_issue(self, number: int, comment: str) -> None:
        self.add_comment(number, comment)
        self._request(
            "PATCH",
            f"/repos/{self.repo}/issues/{number}",
            {"state": "closed"},
        )


def load_report(path: Path) -> MetaReport | None:
    """Load a metatest JSON report, returning None when missing or malformed."""
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None

    channel = str(raw.get("channel", "nixos-unstable"))
    passed = [str(item) for item in raw.get("passed", [])]
    failed: list[ContractFailure] = []
    for item in raw.get("failed", []):
        if not isinstance(item, dict) or "contract_id" not in item:
            continue
        failed.append(
            ContractFailure(
                contract_id=str(item["contract_id"]),
                class_name=str(item.get("class_name", item["contract_id"])),
                source_file=str(item.get("source_file", "")),
                missing_options=[str(x) for x in item.get("missing_options", [])],
                missing_packages=[str(x) for x in item.get("missing_packages", [])],
                default_mismatches=[str(x) for x in item.get("default_mismatches", [])],
            )
        )
    return MetaReport(channel=channel, passed=passed, failed=failed)


def extract_contract_id(body: str) -> str | None:
    match = _CONTRACT_MARKER_RE.search(body)
    return match.group(1) if match else None


def extract_batch_ids(body: str) -> list[str] | None:
    match = _BATCH_MARKER_RE.search(body)
    if not match:
        return None
    return [part.strip() for part in match.group(1).split(",") if part.strip()]


def extract_fingerprint(body: str) -> str | None:
    match = _FINGERPRINT_MARKER_RE.search(body)
    return match.group(1) if match else None


def merged_labels(existing_labels: list[str], new_managed: list[str]) -> list[str]:
    """Preserve non-managed human labels while replacing managed drift labels."""
    human = [lbl for lbl in existing_labels if lbl not in MANAGED_LABELS]
    return list(dict.fromkeys([*human, *new_managed]))


def _batch_fingerprint(failures: list[ContractFailure]) -> str:
    payload = {
        failure.contract_id: failure.payload()
        for failure in sorted(failures, key=lambda item: item.contract_id)
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _render_failure_sections(failure: ContractFailure) -> list[str]:
    lines: list[str] = []
    if failure.missing_options:
        lines.append("### Missing options")
        lines.extend(f"- `{opt}`" for opt in failure.missing_options)
        lines.append("")
    if failure.missing_packages:
        lines.append("### Missing claimed packages")
        lines.extend(f"- `{pkg}`" for pkg in failure.missing_packages)
        lines.append("")
    if failure.default_mismatches:
        lines.append("### Default mismatches")
        lines.extend(f"- `{mismatch}`" for mismatch in failure.default_mismatches)
        lines.append("")
    return lines


def render_module_body(
    failure: ContractFailure,
    *,
    channel: str,
    run_url: str,
    today: str,
) -> str:
    fp = failure.fingerprint()
    lines = [
        f"Contract validation failed for `{failure.contract_id}` (`{failure.class_name}`) against `{channel}`.",
        "",
    ]
    if failure.source_file:
        lines.append(f"- **Contract:** `{failure.source_file}`")
    lines.extend(
        [
            f"- **Channel:** `{channel}`",
            f"- **Run:** {run_url}",
            f"- **Last seen:** {today}",
            "",
        ]
    )
    lines.extend(_render_failure_sections(failure))
    lines.extend(
        [
            f"<!-- meta-contract: {failure.contract_id} -->",
            f"<!-- drift-fingerprint: {fp} -->",
        ]
    )
    return "\n".join(lines)


def render_batch_body(
    batch_ids: list[str],
    *,
    failed_by_id: dict[str, ContractFailure],
    passed_ids: set[str],
    channel: str,
    run_url: str,
    today: str,
    burst_threshold: int,
) -> str:
    sorted_ids = sorted(dict.fromkeys(batch_ids))
    still_failing = [failed_by_id[cid] for cid in sorted_ids if cid in failed_by_id]
    fp = _batch_fingerprint(still_failing)

    lines = [
        (
            f"Burst guard tripped (`> {burst_threshold}` simultaneous new contract failures) "
            f"against `{channel}`. Grouped into a single issue to avoid tracker churn."
        ),
        "",
        f"- **Channel:** `{channel}`",
        f"- **Run:** {run_url}",
        f"- **Last seen:** {today}",
        "",
        "### Contracts",
    ]
    for cid in sorted_ids:
        if cid in passed_ids:
            lines.append(f"- [x] `{cid}` — resolved")
        elif cid in failed_by_id:
            lines.append(f"- [ ] `{cid}` — {failed_by_id[cid].short_summary()}")
        else:
            lines.append(f"- [ ] `{cid}` — not evaluated in latest run")

    if still_failing:
        lines.extend(["", "### Current details"])
        for failure in still_failing:
            lines.append(f"#### `{failure.contract_id}` (`{failure.class_name}`)")
            if failure.source_file:
                lines.append(f"Contract: `{failure.source_file}`")
            if failure.missing_options:
                opts = ", ".join(f"`{opt}`" for opt in failure.missing_options)
                lines.append(f"- Missing options: {opts}")
            if failure.missing_packages:
                pkgs = ", ".join(f"`{pkg}`" for pkg in failure.missing_packages)
                lines.append(f"- Missing claimed packages: {pkgs}")
            if failure.default_mismatches:
                mismatches = ", ".join(f"`{m}`" for m in failure.default_mismatches)
                lines.append(f"- Default mismatches: {mismatches}")
            lines.append("")

    lines.extend(
        [
            f"<!-- meta-batch: {','.join(sorted_ids)} -->",
            f"<!-- drift-fingerprint: {fp} -->",
        ]
    )
    return "\n".join(lines)


def _ensure_labels(client: GitHubClient, names: list[str], ensured: set[str]) -> None:
    for name in names:
        if name in ensured:
            continue
        spec = LABEL_SPECS.get(name)
        if spec is None:
            continue
        color, description = spec
        client.ensure_label(name, color, description)
        ensured.add(name)


def sync_drift_issues(
    report: MetaReport,
    client: GitHubClient,
    *,
    run_url: str,
    today: str | None = None,
    burst_threshold: int = 5,
) -> SyncSummary:
    """Reconcile open drift issues with the latest metatest report."""
    summary = SyncSummary()
    if not report.passed and not report.failed:
        summary.skipped = True
        return summary

    day = today or dt.date.today().isoformat()
    passed_ids = set(report.passed)
    failed_by_id = {failure.contract_id: failure for failure in report.failed}
    ensured_labels: set[str] = set()

    open_issues = client.list_open_issues(DRIFT_LABEL)
    module_issues: dict[str, GitHubIssue] = {}
    batch_issues: list[tuple[GitHubIssue, list[str]]] = []

    for issue in open_issues:
        contract_id = extract_contract_id(issue.body)
        if contract_id:
            module_issues[contract_id] = issue
            continue
        batch_ids = extract_batch_ids(issue.body)
        if batch_ids:
            batch_issues.append((issue, batch_ids))

    # Reconcile existing per-module issues.
    for contract_id, issue in sorted(module_issues.items()):
        if contract_id in passed_ids:
            client.close_issue(
                issue.number,
                f"Contract `{contract_id}` passed in the latest metatest run: {run_url}",
            )
            summary.closed.append(issue.number)
            continue

        failure = failed_by_id.get(contract_id)
        if failure is None:
            continue

        new_managed = [DRIFT_LABEL, *failure.kind_labels()]
        new_labels = merged_labels(issue.labels, new_managed)
        new_body = render_module_body(
            failure, channel=report.channel, run_url=run_url, today=day
        )
        old_fp = extract_fingerprint(issue.body)
        new_fp = failure.fingerprint()
        old_managed = {lbl for lbl in issue.labels if lbl in MANAGED_LABELS}

        if old_fp != new_fp or old_managed != set(new_managed):
            _ensure_labels(client, new_managed, ensured_labels)
            client.update_issue(issue.number, body=new_body, labels=new_labels)
            client.add_comment(
                issue.number,
                f"Drift details updated ({failure.short_summary()}) in run: {run_url}",
            )
            summary.updated_commented.append(issue.number)
        elif new_body != issue.body:
            client.update_issue(issue.number, body=new_body, labels=new_labels)
            summary.updated_silent.append(issue.number)

    # Reconcile existing batch issues.
    covered_by_batches: set[str] = set()
    for issue, batch_ids in batch_issues:
        for cid in batch_ids:
            if cid in failed_by_id:
                covered_by_batches.add(cid)

        if all(cid in passed_ids for cid in batch_ids):
            client.close_issue(
                issue.number,
                f"All {len(batch_ids)} contracts in this batch passed in run: {run_url}",
            )
            summary.closed.append(issue.number)
            continue

        still_failing = [failed_by_id[cid] for cid in batch_ids if cid in failed_by_id]
        union_kinds = sorted(
            {lbl for failure in still_failing for lbl in failure.kind_labels()}
        )
        new_managed = [DRIFT_LABEL, BATCH_LABEL, *union_kinds]
        new_labels = merged_labels(issue.labels, new_managed)
        new_body = render_batch_body(
            batch_ids,
            failed_by_id=failed_by_id,
            passed_ids=passed_ids,
            channel=report.channel,
            run_url=run_url,
            today=day,
            burst_threshold=burst_threshold,
        )
        old_fp = extract_fingerprint(issue.body)
        new_fp = _batch_fingerprint(still_failing)
        old_managed = {lbl for lbl in issue.labels if lbl in MANAGED_LABELS}

        if old_fp != new_fp or old_managed != set(new_managed):
            resolved_count = sum(1 for cid in batch_ids if cid in passed_ids)
            remaining_count = len(still_failing)
            _ensure_labels(client, new_managed, ensured_labels)
            client.update_issue(issue.number, body=new_body, labels=new_labels)
            client.add_comment(
                issue.number,
                (
                    f"Batch drift updated: {resolved_count} resolved, "
                    f"{remaining_count} still failing. Run: {run_url}"
                ),
            )
            summary.updated_commented.append(issue.number)
        elif new_body != issue.body:
            client.update_issue(issue.number, body=new_body, labels=new_labels)
            summary.updated_silent.append(issue.number)

    # Create issues for untracked failures (with burst guard).
    untracked = [
        failed_by_id[cid]
        for cid in sorted(failed_by_id)
        if cid not in module_issues and cid not in covered_by_batches
    ]
    if not untracked:
        return summary

    if len(untracked) <= burst_threshold:
        for failure in untracked:
            labels = [DRIFT_LABEL, *failure.kind_labels()]
            _ensure_labels(client, labels, ensured_labels)
            body = render_module_body(
                failure, channel=report.channel, run_url=run_url, today=day
            )
            title = f"drift({failure.contract_id}): nixpkgs contract validation failed"
            client.create_issue(title, body, labels)
            summary.created.append(failure.contract_id)
    else:
        union_kinds = sorted(
            {lbl for failure in untracked for lbl in failure.kind_labels()}
        )
        labels = [DRIFT_LABEL, BATCH_LABEL, *union_kinds]
        _ensure_labels(client, labels, ensured_labels)
        batch_ids = [failure.contract_id for failure in untracked]
        body = render_batch_body(
            batch_ids,
            failed_by_id=failed_by_id,
            passed_ids=passed_ids,
            channel=report.channel,
            run_url=run_url,
            today=day,
            burst_threshold=burst_threshold,
        )
        title = f"drift(batch): {len(untracked)} nixpkgs contracts failed ({day})"
        client.create_issue(title, body, labels)
        summary.created_batch = len(untracked)

    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--run-url", required=True)
    parser.add_argument("--burst-threshold", type=int, default=5)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    args = parser.parse_args(argv)

    report = load_report(args.report)
    if report is None:
        print(f"No valid metatest report found at {args.report}; skipping issue sync.")
        return 0

    if not report.passed and not report.failed:
        print("Metatest report evaluated 0 contracts; skipping issue sync.")
        return 0

    if not args.repo or not args.token:
        print(
            "Missing --repo/GITHUB_REPOSITORY or --token/GITHUB_TOKEN.", file=sys.stderr
        )
        return 1

    client = RestGitHubClient(args.repo, args.token)
    summary = sync_drift_issues(
        report,
        client,
        run_url=args.run_url,
        burst_threshold=args.burst_threshold,
    )
    print(
        f"Drift sync complete: created={len(summary.created)}, "
        f"created_batch={summary.created_batch}, "
        f"updated_commented={len(summary.updated_commented)}, "
        f"updated_silent={len(summary.updated_silent)}, "
        f"closed={len(summary.closed)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
