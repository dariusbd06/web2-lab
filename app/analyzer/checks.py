import ast
import json
import logging
import os
import re
import subprocess
from typing import Any, Dict, List, Set, Tuple

logger = logging.getLogger(__name__)


# --isolated: a repository's own configuration cannot switch rules off.
# --no-cache: the workspace is mounted read-only, so ruff cannot write .ruff_cache.
# --select: likely mistakes only (D-015); the defaults of newer Ruff versions are mostly style.
RUFF_COMMAND = [
    "ruff", "check", "--no-cache", "--isolated", "--select", "E4,E7,E9,F",
    "--output-format=json", ".",
]


def detect_languages(repo_dir: str) -> Set[str]:
    """Detect programming languages present in the repository."""
    languages: Set[str] = set()

    indicators = {
        "python": [".py", "pyproject.toml", "requirements.txt", "setup.py", "Pipfile"],
        "javascript": [".js", ".jsx", ".ts", ".tsx", "package.json"],
        "php": [".php", "composer.json"],
    }

    ignored = ("node_modules", "vendor", ".venv")
    for root, dirs, files in os.walk(repo_dir):
        # Prune hidden & dependency dirs
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ignored]

        for f in files:
            if os.path.islink(os.path.join(root, f)):
                continue  # could point at a file on the worker host
            for lang, ext_list in indicators.items():
                if f in ext_list or any(f.endswith(ext) for ext in ext_list if ext.startswith(".")):
                    languages.add(lang)

    return languages


def calculate_diff_metrics(repo_dir: str) -> Dict[str, int]:
    """Calculate files changed, lines added and lines removed via git diff if git repo."""
    metrics = {"files_changed": 0, "lines_added": 0, "lines_removed": 0}

    git_dir = os.path.join(repo_dir, ".git")
    if not os.path.exists(git_dir):
        return metrics

    try:
        # Check diff against parent commit HEAD~1 or empty tree
        cmd = ["git", "diff", "--no-ext-diff", "--no-textconv", "--shortstat", "HEAD~1", "HEAD"]
        res = subprocess.run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=5)
        if res.returncode == 0 and res.stdout.strip():
            # Example output: "3 files changed, 45 insertions(+), 12 deletions(-)"
            parts = res.stdout.strip().split(",")
            for p in parts:
                p = p.strip()
                if "file" in p:
                    metrics["files_changed"] = int(p.split()[0])
                elif "insertion" in p:
                    metrics["lines_added"] = int(p.split()[0])
                elif "deletion" in p:
                    metrics["lines_removed"] = int(p.split()[0])
    except Exception as exc:
        logger.debug("Could not calculate git diff: %s", exc)

    return metrics


def calculate_python_complexity(repo_dir: str) -> Tuple[float, int, List[Dict[str, Any]]]:
    """Calculate cyclomatic complexity on Python files using AST."""
    complexities: List[int] = []
    findings: List[Dict[str, Any]] = []

    ignored = ("node_modules", "vendor", ".venv")
    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ignored]
        for file in files:
            if not file.endswith(".py"):
                continue
            abs_path = os.path.join(root, file)
            if os.path.islink(abs_path):
                continue
            rel_path = os.path.relpath(abs_path, repo_dir).replace("\\", "/")

            try:
                with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
                    tree = ast.parse(f.read())
            except Exception:
                continue

            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    cc = 1  # Base complexity
                    branch_nodes = (
                        ast.If, ast.While, ast.For, ast.AsyncFor,
                        ast.ExceptHandler, ast.With, ast.Assert,
                    )
                    for sub in ast.walk(node):
                        if isinstance(sub, branch_nodes):
                            cc += 1
                        elif isinstance(sub, ast.BoolOp):
                            cc += len(sub.values) - 1

                    complexities.append(cc)
                    if cc > 10:
                        findings.append({
                            "tool_name": "complexity",
                            "category": "complexity",
                            "severity": "warning" if cc <= 15 else "error",
                            "file_path": rel_path,
                            "line_number": node.lineno,
                            "rule_id": "CYCLOMATIC_COMPLEXITY",
                            "message": (
                                f"Function '{node.name}' has high cyclomatic complexity ({cc} > 10)"
                            ),
                            "details": {"function": node.name, "complexity": cc},
                        })

    avg_cc = round(sum(complexities) / len(complexities), 2) if complexities else 1.0
    max_cc = max(complexities) if complexities else 1
    return avg_cc, max_cc, findings


def parse_ruff_output(output_json: str) -> List[Dict[str, Any]]:
    """Parse JSON output from ruff check."""
    findings: List[Dict[str, Any]] = []
    if not output_json.strip():
        return findings

    try:
        data = json.loads(output_json)
        for item in data:
            findings.append({
                "tool_name": "ruff",
                "category": "lint",
                "severity": "error" if item.get("code", "").startswith("E") else "warning",
                "file_path": item.get("filename", ""),
                "line_number": item.get("location", {}).get("row", 1),
                "rule_id": item.get("code", ""),
                "message": item.get("message", ""),
                "details": item,
            })
    except Exception as exc:
        logger.debug("Failed to parse ruff output: %s", exc)

    return findings


def lint_run(output: str) -> Tuple[str, List[Dict[str, Any]]]:
    """("ok", findings), or ("could_not_run", []) when ruff did not finish properly.

    Ruff exits 0 (clean) or 1 (findings) and prints a JSON list. Anything else must
    never be read as "no problems".
    """
    exit_code = getattr(output, "exit_code", None)
    try:
        report = json.loads(output)
    except ValueError:
        return "could_not_run", []
    if not isinstance(report, list) or exit_code not in (None, 0, 1):
        return "could_not_run", []
    findings = parse_ruff_output(output)
    for finding in findings:
        finding["file_path"] = finding["file_path"].removeprefix("/workspace/")
    return "ok", findings


def parse_pip_audit_output(output_json: str) -> Tuple[Dict[str, int], List[Dict[str, Any]]]:
    """Parse JSON output from pip-audit."""
    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    findings: List[Dict[str, Any]] = []
    if not output_json.strip():
        return counts, findings

    try:
        data = json.loads(output_json)
        # pip-audit outputs dependencies with vulns
        deps = data.get("dependencies", []) if isinstance(data, dict) else []
        for dep in deps:
            for vuln in dep.get("vulns", []):
                vuln_id = vuln.get("id", "UNKNOWN")
                desc = vuln.get("description", "")
                counts["high"] += 1

                findings.append({
                    "tool_name": "pip-audit",
                    "category": "audit",
                    "severity": "high",
                    "file_path": "requirements.txt",
                    "line_number": 1,
                    "rule_id": vuln_id,
                    "message": f"Vulnerability {vuln_id} in {dep.get('name')}: {desc[:100]}",
                    "details": vuln,
                })
    except Exception as exc:
        logger.debug("Failed to parse pip-audit output: %s", exc)

    return counts, findings


def parse_npm_audit_output(output_json: str) -> Tuple[Dict[str, int], List[Dict[str, Any]]]:
    """Parse JSON output from npm audit."""
    counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    findings: List[Dict[str, Any]] = []
    if not output_json.strip():
        return counts, findings

    try:
        data = json.loads(output_json)
        metadata = data.get("metadata", {}).get("vulnerabilities", {})
        counts["critical"] = metadata.get("critical", 0)
        counts["high"] = metadata.get("high", 0)
        counts["medium"] = metadata.get("moderate", 0)
        counts["low"] = metadata.get("low", 0)

        for name, adv in data.get("vulnerabilities", {}).items():
            findings.append({
                "tool_name": "npm-audit",
                "category": "audit",
                "severity": adv.get("severity", "medium"),
                "file_path": "package.json",
                "line_number": 1,
                "rule_id": f"NPM_{name.upper()}",
                "message": f"Vulnerability in package '{name}' (severity: {adv.get('severity')})",
                "details": adv,
            })
    except Exception as exc:
        logger.debug("Failed to parse npm audit output: %s", exc)

    return counts, findings


def calculate_quality_score(
    test_metrics: Dict[str, int],
    lint_findings_count: int,
    avg_complexity: float,
    audit_critical_count: int,
    secret_findings_count: int,
) -> float:
    """Calculate aggregate quality score (0.0 to 100.0).

    Base: 100.0
    Deductions:
      - Failed tests: -20 per failed test
      - Lint issues: -1 per issue (max -25)
      - High complexity: -10 if avg > 10, -20 if avg > 20
      - Critical CVEs: -15 per critical CVE
      - Secret detected: -30 per secret finding
    """
    score = 100.0

    # Tests deduction
    failed_tests = test_metrics.get("failed", 0)
    score -= failed_tests * 20.0

    # Lint deduction
    score -= min(lint_findings_count * 1.0, 25.0)

    # Complexity deduction
    if avg_complexity > 20:
        score -= 20.0
    elif avg_complexity > 10:
        score -= 10.0

    # Security & secrets deduction (D-004)
    score -= audit_critical_count * 15.0
    score -= secret_findings_count * 30.0

    return max(0.0, min(100.0, round(score, 1)))


_PYTEST_COUNT = re.compile(r"(\d+) (passed|failed|errors?)\b")
_JEST_SUMMARY = re.compile(r"^Tests:\s+(.*\d+ total)", re.M)
_MOCHA = re.compile(r"^\s*(\d+) (passing|failing)\b", re.M)
_TAP = re.compile(r"^# (pass|fail) (\d+)\s*$", re.M)
_PHPUNIT_OK = re.compile(r"^OK \((\d+) tests?,", re.M)
_PHPUNIT_FAIL = re.compile(r"^Tests: (\d+), Assertions: \d+(.*)$", re.M)


def parse_test_output(output: str) -> Dict[str, int]:
    """Extract passed/failed/total from pytest, Jest, Mocha, node:test (TAP) or PHPUnit
    summaries (D-008). Unknown output or no tests gives zeros."""
    passed = failed = 0

    jest = _JEST_SUMMARY.findall(output)
    mocha = _MOCHA.findall(output)
    tap = _TAP.findall(output)
    php_ok = _PHPUNIT_OK.findall(output)
    php_fail = _PHPUNIT_FAIL.findall(output)
    pytest_lines = [
        line for line in output.splitlines()
        if re.search(r"\bin \d+(\.\d+)?s\b", line) and _PYTEST_COUNT.search(line)
    ]

    if jest:
        for n, kind in re.findall(r"(\d+) (passed|failed)", jest[-1]):
            if kind == "passed":
                passed = int(n)
            else:
                failed = int(n)
    elif php_fail:
        total, rest = php_fail[-1]
        failed = sum(int(n) for n in re.findall(r"(?:Failures|Errors): (\d+)", rest))
        passed = int(total) - failed
    elif php_ok:
        passed = int(php_ok[-1])
    elif mocha:
        for n, kind in mocha:
            if kind == "passing":
                passed = int(n)
            else:
                failed = int(n)
    elif tap:
        for kind, n in tap:
            if kind == "pass":
                passed = int(n)
            else:
                failed = int(n)
    elif pytest_lines:
        for n, kind in _PYTEST_COUNT.findall(pytest_lines[-1]):
            if kind == "passed":
                passed += int(n)
            else:
                failed += int(n)

    return {"passed": passed, "failed": failed, "total": passed + failed}


_NO_TESTS = re.compile(
    r"no tests ran|no tests collected|no tests found|No tests executed|no test specified"
    r"|Missing script:\s*\W?test|^# tests 0\s*$|^\s*0 passing|phpunit \[options\]",
    re.I | re.M,
)
_COLLECTION_FAILED = re.compile(r"Interrupted: \d+ errors? during collection")


def classify_test_run(output: str, counts: Dict[str, int]) -> str:
    """"ok" (tests ran), "none" (there are none) or "could_not_run" (D-013)."""
    if _COLLECTION_FAILED.search(output):
        return "could_not_run"
    if counts["total"] > 0:
        return "ok"
    return "none" if _NO_TESTS.search(output) else "could_not_run"

