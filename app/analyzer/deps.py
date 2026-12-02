"""What the dependency-install container is allowed to see (D-012).

The install container has network access, so it never mounts repository code. It gets
only a manifest rebuilt here from plain registry dependencies, which are installed as
prebuilt packages with install scripts off. Anything that could build from source,
run code or fetch from somewhere else is refused.
"""
import json
import os
import re
from typing import Dict, List, Optional

MAX_MANIFEST_BYTES = 256 * 1024
INSTALL_OK = "web2lab-install-ok"

_CLAUSE = r"(?:===|==|>=|<=|~=|!=|<|>)\s*[A-Za-z0-9.*+!_-]+"
_REQUIREMENT = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*"
    r"(?:\[[A-Za-z0-9._, -]+\])?"
    rf"\s*(?:{_CLAUSE}(?:\s*,\s*{_CLAUSE})*)?"
    r"\s*(?:;[A-Za-z0-9_.<>=!~'\" ()-]+)?"
)
_NPM_NAME = re.compile(r"(?:@[a-z0-9~-][a-z0-9._~-]*/)?[A-Za-z0-9~-][A-Za-z0-9._~-]*")
# A semver range or a dist-tag: no ':' or '/', so no URL, path, git or alias spec
_NPM_SPEC = re.compile(r"[A-Za-z0-9.*^~<>=| +_-]*")

INSTALL_COMMANDS: Dict[str, List[str]] = {
    "python": [
        "sh", "-c",
        "mkdir -p /deps/tmp && cd /tmp && HOME=/tmp TMPDIR=/deps/tmp PIP_CONFIG_FILE=/dev/null "
        "pip install --only-binary=:all: --no-cache-dir --disable-pip-version-check "
        f"--target /deps/site -r /workspace/requirements.txt 2>&1 && echo {INSTALL_OK}",
    ],
    "javascript": [
        "sh", "-c",
        "mkdir -p /deps/tmp /deps/app && cp /workspace/package.json /deps/app/ && cd /deps/app "
        "&& HOME=/tmp TMPDIR=/deps/tmp npm install --ignore-scripts --no-audit --no-fund "
        f"--no-package-lock --git=/bin/false --cache /deps/tmp/npm 2>&1 && echo {INSTALL_OK}",
    ],
}
MANIFEST_NAMES = {"python": "requirements.txt", "javascript": "package.json"}


class DependencyError(Exception):
    """The declared dependencies cannot be installed safely."""


def _read(repo_dir: str, name: str) -> Optional[str]:
    path = os.path.join(repo_dir, name)
    if os.path.islink(path):
        # A link could point at a file on the worker host
        raise DependencyError(f"{name} is a symbolic link")
    if not os.path.isfile(path):
        return None
    if os.path.getsize(path) > MAX_MANIFEST_BYTES:
        raise DependencyError(f"{name} is too large")
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        return fh.read()


def python_requirements(repo_dir: str) -> Optional[str]:
    """requirements.txt reduced to plain index requirements; None if nothing to install."""
    text = _read(repo_dir, "requirements.txt")
    if text is None:
        return None
    kept = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        if not _REQUIREMENT.fullmatch(line):
            # Never echo the line: it may hold a credential in a URL (D-004)
            raise DependencyError(
                f"requirements.txt line {number}: only plain package names and versions "
                "are supported"
            )
        kept.append(line)
    return "\n".join(kept) + "\n" if kept else None


def node_manifest(repo_dir: str) -> Optional[str]:
    """A new package.json holding only registry dependencies; None if nothing to install."""
    text = _read(repo_dir, "package.json")
    if text is None:
        return None
    try:
        data = json.loads(text)
        sections = {k: data.get(k) or {} for k in ("dependencies", "devDependencies")}
        entries = [(n, s) for section in sections.values() for n, s in section.items()]
    except (ValueError, AttributeError) as exc:
        raise DependencyError("package.json is not valid") from exc
    for name, spec in entries:
        if not (
            _NPM_NAME.fullmatch(name)
            and isinstance(spec, str)
            and _NPM_SPEC.fullmatch(spec)
            and not spec.endswith((".tgz", ".tar", ".tar.gz"))
        ):
            raise DependencyError("package.json: only registry versions are supported")
    if not entries:
        return None
    return json.dumps(
        {"name": "web2lab-deps", "private": True, **{k: v for k, v in sections.items() if v}}
    )


def manifest_for(repo_dir: str, language: str) -> Optional[str]:
    if language == "python":
        return python_requirements(repo_dir)
    if language == "javascript":
        return node_manifest(repo_dir)
    return None
