# Ephemeral Docker Runner (`web2-lab-runner`)

Lightweight Docker image for isolated multi-language code analysis (Python, JS/TS, PHP) adhering strictly to [D-002](file:///home/darius/Work/web2-lab/docs/agents/DECISIONS.md#D-002).

## Installed Tools
- **Python:** `ruff` (linter), `pytest` (tests), `radon` (cyclomatic complexity), `pip-audit` (vulnerabilities).
- **JavaScript/TypeScript:** `nodejs`, `npm`, `eslint`.
- **PHP:** `php-cli`, `composer`.
- **VCS:** `git` (shallow clone only).

## Security Constraints Enforced by Orchestrator
- **Network Isolation:** `--network=none` during code analysis and test execution.
- **Resource Bounds:** `--memory=512m`, `--cpus=1.0`, `--pids-limit=64`.
- **Read-Only Root FS:** `--read-only` with isolated size-capped `/tmp` tmpfs.
- **Capabilities:** Dropped all Linux capabilities (`--cap-drop=ALL`).
- **User:** Non-root `runner` (UID 1000, GID 1000).
- **Scripts:** Dependency installation strictly disabled (`--ignore-scripts`, `--no-scripts`).
- **Timeout:** Hard execution timeout with automated `docker kill`.
