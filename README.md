# web2-lab

Automated code review for student projects, triggered by GitHub webhooks, with developer
portfolios, SVG badges and professor dashboards.

Live: <https://web2-lab-qq7i.onrender.com> (free tier: the first request after a pause can take
about a minute).

## Features

- Sign in with GitHub; connect a repository from the dashboard (the webhook is added for you).
- On every push or pull request: lint (Python, Ruff rules `E4,E7,E9,F`), tests (pytest, npm test, PHPUnit),
  cyclomatic complexity (Python) and secret detection, combined into a score from 0 to 100.
- History and trends per repository, an automatic pull request comment, cached SVG badges.
- Public portfolio at `/u/{username}`; each repository can be hidden.
- Classes for professors, with risk signals and CSV/JSON export.
- User guide at `/docs`.

## Architecture

```text
GitHub ──webhook (HMAC)──> FastAPI web app ──> PostgreSQL
                               │  Jinja2 + HTMX pages
                               └──> Redis (RQ queue, sessions, idempotency, badge cache)
                                       │
                                   RQ worker ──Docker SDK──> ephemeral containers
```

| Part | Path |
|---|---|
| Web app and pages | `app/main.py`, `app/api/`, `app/web/`, `app/templates/` |
| Worker | `app/worker/` |
| Analysis and sandbox | `app/analyzer/` |
| Data model and migrations | `app/models/`, `alembic/` |
| Decisions, patterns, open questions | `docs/agents/` |
| Comparison with other tools | `docs/RESEARCH.md` |
| User discovery: assumptions and interview guide | `docs/INTERVIU.md` |

## How it works

1. GitHub sends a webhook signed with a secret unique to the repository.
2. The web app verifies it, ignores duplicate deliveries, cancels older jobs on the same
   branch and queues a new one.
3. The worker fetches exactly that commit (or the pull request head) with its parent.
4. Dependencies from `requirements.txt` or `package.json` are installed in a separate
   container; lint and tests then run in containers without network access.
5. The score starts at 100: −20 per failed test, −1 per lint issue (at most −25), −10 or −20
   for high average complexity, −30 per counted secret. If lint or tests cannot run, the
   report says so; it never shows that as a clean result.

## Sandbox security

- Containers that see repository code have **no network**, run as a non-root user, drop all
  capabilities, use a read-only root file system and have CPU, memory, process and time limits.
- The dependency container has network access but never mounts the repository: it gets a
  manifest rebuilt from plain registry packages, installed prebuilt with install scripts off.
- On the worker host, repository files are only read, never executed, and symbolic links are
  never followed. Only `https://github.com/` repositories are fetched.
- Secrets found in code are stored as type, file, line and 8 hash characters, never the value.
- Every response carries `nosniff`, `X-Frame-Options: DENY`, a strict referrer policy and a
  permissions policy that disables camera, microphone and geolocation.
- A professor can read, never change, the reports of students in their own classes.
- Webhooks need the repository's secret; the OAuth `state` is bound to the browser; session
  cookies are HttpOnly and SameSite=Lax.

## Setup

Requirements: Python 3.12+, Docker, PostgreSQL and Redis (both in `docker-compose.yml`).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill in the GitHub OAuth app and a random SECRET_KEY
docker compose up -d
docker build -t web2-lab-runner:latest docker/runner
alembic upgrade head
uvicorn app.main:app --port 8000 --reload
python3 -m app.worker.runner    # in a second terminal
```

In the GitHub OAuth app, the callback URL is `<APP_URL>/auth/github/callback`. GitHub needs a
public `APP_URL` to deliver webhooks.

| Variable | Purpose |
|---|---|
| `DATABASE_URL`, `REDIS_URL` | storage and queue |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | OAuth app |
| `APP_URL`, `GITHUB_REDIRECT_URI` | public address and callback, if they differ from the default |
| `ADMIN_GITHUB_LOGINS` | comma-separated usernames that become admin at sign-in |
| `APP_ENV`, `APP_DEBUG` | `production` and `false` when deployed |

### Deploying on Render

`render.yaml` creates the web service, PostgreSQL and Key Value on the free tier; the service
runs `python -m app.serve` (migrations, then the server). Render gives a service no Docker
daemon, so run the worker on a machine with Docker, pointed at the external database and Key
Value URLs.

### Tests

```bash
pytest tests/ -v
ruff check app/ tests/
mypy app/
```

## Known limitations

- The dependency audit does not run yet; its badge shows "not run".
- Lint and complexity cover Python only. PHP packages and `pyproject.toml`-only projects get no
  dependency installation.
- Private repositories cannot be fetched.
- Code under test can print a false test summary; the score is a learning aid, not a proctor.
- GitHub access tokens are stored unencrypted and requested with the `repo` scope.
- The dependency container uses Docker's default network, and installs have no disk limit.
- Free tier: the database expires after 30 days and Key Value is not persisted.
