import logging
from typing import Any, Dict, List, Optional

import httpx

from app.analyzer.secrets import is_counted_secret
from app.models.analysis import AnalysisFinding, AnalysisJob
from app.models.repository import Repository

logger = logging.getLogger(__name__)

COMMENT_MARKER = "<!-- web2-lab-pr-comment -->"


def format_pr_comment_body(
    job: AnalysisJob,
    repo: Repository,
    comparison: Dict[str, Any],
    findings: List[AnalysisFinding],
) -> str:
    """Format structured markdown PR review comment adhering to D-004."""
    score = job.score or 0.0
    score_delta_str = ""
    if comparison.get("has_previous"):
        delta = comparison.get("score_delta", 0.0)
        sign = "+" if delta > 0 else ""
        score_delta_str = f" ({sign}{delta})"

    metrics = job.metrics or {}
    tests = metrics.get("tests", {})
    complexity = metrics.get("complexity", {})
    audit = metrics.get("audit", {})

    status_badge = "🟢 PASS" if score >= 80 else ("🟡 WARNING" if score >= 60 else "🔴 CRITICAL")

    tests_summary = f"{tests.get('passed', 0)} passed, {tests.get('failed', 0)} failed"
    if metrics.get("test_status") == "could_not_run":
        tests_summary = (
            f"{tests_summary} (some could not run)" if tests.get("total") else "could not run"
        )
    audit_summary = f"Critical: {audit.get('critical', 0)}, High: {audit.get('high', 0)}"
    if metrics.get("audit_status") == "not_run":
        audit_summary = "not run"
    lint_summary = f"{metrics.get('lint_count', 0)} issues"
    if metrics.get("lint_status") == "could_not_run":
        lint_summary = "could not run"
    tests_delta = f"{comparison.get('tests_failed_delta', 0):+d} failed"
    lint_delta = f"{comparison.get('lint_issues_delta', 0):+d}"
    cc_delta = f"{comparison.get('avg_complexity_delta', 0.0):+.2f}"
    cc_summary = f"Avg: {complexity.get('avg', 1.0)} (Max: {complexity.get('max', 1)})"

    # Table of key metrics
    body = [
        COMMENT_MARKER,
        f"## 🧪 web2-lab Automated Review: {status_badge}",
        f"**Commit:** `{job.commit_sha[:7]}` | **Branch:** `{job.branch}`",
        "",
        "| Metric | Result | Delta |",
        "| :--- | :--- | :--- |",
        f"| **Quality Score** | **{score}/100** | {score_delta_str or '—'} |",
        f"| **Tests** | {tests_summary} | {tests_delta} |",
        f"| **Lint Issues** | {lint_summary} | {lint_delta} |",
        f"| **Cyclomatic Complexity** | {cc_summary} | {cc_delta} |",
        f"| **Vulnerabilities** | {audit_summary} | — |",
        "",
    ]

    # Secrets Section (D-004: strictly NO plain secrets, only partial hash)
    secret_findings = [f for f in findings if is_counted_secret(f.category, f.details)]
    test_secrets = [
        f for f in findings
        if f.category == "secret" and not is_counted_secret(f.category, f.details)
    ]
    if secret_findings:
        body.append("### 🚨 Security Alert: Secrets Detected")
        body.append("> [!CAUTION]")
        body.append(
            "> Hard-coded credentials detected! Remove them immediately and revoke exposed keys."
        )
        body.append("")
        body.append("| Rule | File | Line | Partial Hash (SHA-256) |")
        body.append("| :--- | :--- | :--- | :--- |")
        for sf in secret_findings:
            line_str = str(sf.line_number) if sf.line_number else "—"
            hash_str = sf.secret_hash or "—"
            body.append(
                f"| `{sf.rule_id}` | `{sf.file_path}` | {line_str} | `{hash_str}` |"
            )
        body.append("")
    else:
        body.append(
            "✅ **No exposed credentials detected outside test files.**" if test_secrets
            else "✅ **No exposed credentials detected.**"
        )
        body.append("")

    if test_secrets:
        body.append("### Possible secrets in test file (no points deducted)")
        body.append("| Rule | File | Line | Partial Hash (SHA-256) |")
        body.append("| :--- | :--- | :--- | :--- |")
        for sf in test_secrets:
            body.append(
                f"| `{sf.rule_id}` (in test file) | `{sf.file_path}` | "
                f"{sf.line_number or '—'} | `{sf.secret_hash or '—'}` |"
            )
        body.append("")

    body.append("---")
    body.append("_Generated automatically by [web2-lab](https://github.com/dariusbd06/web2-lab)_")

    return "\n".join(body)


def post_or_update_pr_comment(
    job: AnalysisJob,
    repo: Repository,
    comparison: Dict[str, Any],
    findings: List[AnalysisFinding],
    access_token: Optional[str] = None,
) -> Optional[int]:
    """Post or update bot comment on the GitHub PR via GitHub REST API (C-005)."""
    if not job.pr_number:
        logger.debug("Job %d is not on a PR; skipping PR comment", job.id)
        return None

    if not repo.enabled_pr_comments:
        logger.info("PR comments disabled for repository %s", repo.full_name)
        return None

    if not access_token:
        logger.warning("No GitHub access token for %s; skipping PR comment", repo.full_name)
        return None

    body_text = format_pr_comment_body(job, repo, comparison, findings)

    headers = {
        "Accept": "application/vnd.github.v3+json",
        "Authorization": f"Bearer {access_token}",
    }

    api = f"https://api.github.com/repos/{repo.full_name}"
    comments_url = f"{api}/issues/{job.pr_number}/comments"

    with httpx.Client(timeout=10.0) as client:
        try:
            # 1. Check for existing comment from web2-lab to avoid spamming
            resp = client.get(comments_url, headers=headers)
            existing_comment_id = None
            if resp.status_code == 200:
                for c in resp.json():
                    if COMMENT_MARKER in c.get("body", ""):
                        existing_comment_id = c["id"]
                        break

            # 2. Update existing or create new
            if existing_comment_id:
                patch_url = f"{api}/issues/comments/{existing_comment_id}"
                patch_resp = client.patch(patch_url, json={"body": body_text}, headers=headers)
                if patch_resp.status_code in (200, 201):
                    logger.info(
                        "Updated existing PR comment %d on %s",
                        existing_comment_id,
                        repo.full_name,
                    )
                    return existing_comment_id
                logger.warning(
                    "GitHub rejected PR comment update on %s: HTTP %d",
                    repo.full_name,
                    patch_resp.status_code,
                )
            else:
                post_resp = client.post(comments_url, json={"body": body_text}, headers=headers)
                if post_resp.status_code in (200, 201):
                    new_id = post_resp.json().get("id")
                    logger.info("Created new PR comment %d on %s", new_id, repo.full_name)
                    return new_id
                logger.warning(
                    "GitHub rejected PR comment on %s: HTTP %d",
                    repo.full_name,
                    post_resp.status_code,
                )

        except Exception as exc:
            logger.error("Failed to post/update PR comment on %s: %s", repo.full_name, exc)

    return None
