import hashlib
import math
import os
import re
from collections import Counter
from typing import Any, Dict, List, Set

# Ignored directory names and files to eliminate false positives
IGNORED_DIRS: Set[str] = {
    ".git",
    "node_modules",
    "vendor",
    ".venv",
    "venv",
    "dist",
    "build",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}

IGNORED_EXTENSIONS: Set[str] = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".zip",
    ".tar",
    ".gz",
    ".pdf",
    ".lock",
}

IGNORED_FILENAMES: Set[str] = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "composer.lock",
    "poetry.lock",
    "Pipfile.lock",
}

# Regex patterns for high-precision token matching
PATTERNS = [
    (
        "AWS Access Key",
        re.compile(r"\b(AKIA[0-9A-Z]{16})\b"),
        0.0,  # Structured format does not require entropy check
    ),
    (
        "GitHub Token",
        re.compile(
            r"\b(ghp_[0-9a-zA-Z]{30,40}|gho_[0-9a-zA-Z]{30,40}|github_pat_[0-9a-zA-Z_]{22,82})\b"
        ),
        0.0,
    ),
    (
        "Stripe API Key",
        re.compile(r"\b([rs]k_(?:live|test)_[0-9a-zA-Z]{24,})\b"),
        0.0,
    ),
    (
        "Slack Token",
        re.compile(r"\b(xox[baprs]-[0-9a-zA-Z]{10,48})\b"),
        0.0,
    ),
    (
        "JWT Token",
        re.compile(
            r"\b(eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"
        ),
        0.0,
    ),
    (
        "Private Key",
        re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----)"),
        0.0,
    ),
    (
        "Generic Secret Assignment",
        re.compile(
            r"""(?i)(?:password|secret|api_key|access_token|private_key|auth_token)\s*[:=]\s*['"]([^\s'"]{8,})['"]"""
        ),
        # Must have Shannon entropy >= 3.2 to prevent matching dummy passwords
        3.2,
    ),
]


# D-010: only this broad rule is informational in test files; recognised tokens always count
GENERIC_RULE = "Generic Secret Assignment"
TEST_DIRS: Set[str] = {"tests", "test", "__tests__"}
_TEST_NAME = re.compile(r"(test_.*\.py|.*_test\.py|.*\.(test|spec)\.(js|jsx|ts|tsx)|.*Test\.php)")


def is_test_file(rel_path: str) -> bool:
    *dirs, name = rel_path.replace("\\", "/").split("/")
    return any(d in TEST_DIRS for d in dirs) or bool(_TEST_NAME.fullmatch(name))


def is_counted_secret(category: str, details: Any) -> bool:
    """A secret that costs points and raises the risk signal (D-010)."""
    return category == "secret" and not (details or {}).get("in_test_file")


def shannon_entropy(data: str) -> float:
    """Calculate the Shannon entropy of a string."""
    if not data:
        return 0.0
    entropy = 0.0
    length = len(data)
    counts = Counter(data)
    for count in counts.values():
        p = count / length
        entropy -= p * math.log2(p)
    return entropy


def compute_partial_hash(secret: str) -> str:
    """Compute first 8 hex characters of SHA-256 hash (D-004)."""
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:8]


def is_ignored_path(rel_path: str) -> bool:
    """Check if the file path should be ignored during secret scanning."""
    parts = rel_path.replace("\\", "/").split("/")
    if any(p in IGNORED_DIRS for p in parts):
        return True

    filename = parts[-1].lower()
    if filename in IGNORED_FILENAMES:
        return True

    if filename.endswith(".min.js") or filename.endswith(".min.css"):
        return True

    _, ext = os.path.splitext(filename)
    if ext in IGNORED_EXTENSIONS:
        return True

    return False


def scan_text_for_secrets(
    content: str,
    file_path: str,
) -> List[Dict[str, Any]]:
    """Scan string content for secrets and return findings strictly without raw values (D-004)."""
    findings: List[Dict[str, Any]] = []

    for line_number, line in enumerate(content.splitlines(), start=1):
        # Skip pure comments or blank lines
        stripped = line.strip()
        if not stripped or stripped.startswith("# ") or stripped.startswith("// "):
            # Still scan .env files even if commented, but ignore standard code comments
            if not file_path.endswith(".env") and not file_path.endswith(".env.local"):
                continue

        for rule_name, pattern, min_entropy in PATTERNS:
            matches = pattern.findall(line)
            for match in matches:
                candidate = match[0] if isinstance(match, tuple) else match
                candidate = candidate.strip()
                if not candidate:
                    continue

                entropy = shannon_entropy(candidate)
                if min_entropy > 0 and entropy < min_entropy:
                    continue

                # Filter obvious mock / dummy values
                lower = candidate.lower()
                if lower in ("change_me", "placeholder", "your_secret_here", "dummy_value"):
                    continue

                # D-004: never store raw secret, store only partial hash (first 8 hex chars)
                secret_hash = compute_partial_hash(candidate)

                in_test = rule_name == GENERIC_RULE and is_test_file(file_path)
                suffix = " in test file" if in_test else ""
                findings.append({
                    "tool_name": "secrets_scanner",
                    "category": "secret",
                    "severity": "info" if in_test else "critical",
                    "file_path": file_path,
                    "line_number": line_number,
                    "rule_id": rule_name,
                    "message": (
                        f"Secret detected of type '{rule_name}'{suffix} (line {line_number})"
                    ),
                    "secret_hash": secret_hash,
                    "details": {
                        "rule": rule_name,
                        "entropy": round(entropy, 2),
                        "in_test_file": in_test,
                    },
                })

    return findings


def scan_file_for_secrets(
    abs_path: str,
    rel_path: str,
) -> List[Dict[str, Any]]:
    """Scan a single file for secrets if not in ignored paths."""
    # A symbolic link could point at a file on the worker host
    if is_ignored_path(rel_path) or os.path.islink(abs_path):
        return []

    try:
        # Limit read to max 2MB per file to avoid memory spikes
        if os.path.getsize(abs_path) > 2 * 1024 * 1024:
            return []
        with open(abs_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        return scan_text_for_secrets(content, rel_path)
    except Exception:
        return []


def scan_directory_for_secrets(
    directory: str,
) -> List[Dict[str, Any]]:
    """Recursively scan an entire directory for secrets."""
    all_findings: List[Dict[str, Any]] = []

    for root, dirs, files in os.walk(directory):
        # Prune ignored directories in-place for fast traversal
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]

        for file in files:
            abs_path = os.path.join(root, file)
            rel_path = os.path.relpath(abs_path, directory).replace("\\", "/")
            findings = scan_file_for_secrets(abs_path, rel_path)
            all_findings.extend(findings)

    return all_findings
