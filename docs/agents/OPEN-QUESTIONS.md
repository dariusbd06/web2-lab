# Open questions — web2-lab

<!-- graffino-agentic:begin v1 -->
> Unknowns. Work that depends on an open question is out of scope until it is
> answered. Only the user answers; an agent never answers by guessing. An agent may
> write a `Proposed answer` the evidence supports; the question stays
> `investigating` until the user confirms it.
> Answered entries stay, with the answer and date, and usually become a D- or PATTERN-.
<!-- graffino-agentic:end -->

## Index
- Q-001 · What is the purpose, domain, and target user of web2-lab? · _answered_
- Q-002 · What tech stack, package manager, and build/test commands will be used? · _answered_
- Q-003 · What UI framework and screenshot tool will be configured? · _answered_
- Q-004 · What release flow and branching strategy will be followed? · _answered_
- Q-005 · May read-only analysis (secret scan, AST complexity, git diff) run on the worker host under D-002? · _answered_
- Q-006 · Where do per-week commit counts come from (portfolio activity chart, cramming signal)? · _answered_
- Q-007 · What exactly is the "cramming" signal: 70% of which commits, within 48h of what? · _answered_
- Q-008 · What does the "zero tests" signal measure while tests are not executed yet? · _answered_
- Q-009 · Portfolio visibility: what is the default, and which projects appear? · _answered_
- Q-010 · When and how should the dependency Audit run?
- Q-011 · How do a repository's dependencies get into the Ephemeral Container for tests? · _answered_
- Q-012 · Should PHP (Composer) and pyproject-only dependencies be installed for tests?
- Q-013 · Where does the analysis worker run when the web app is on Render?

---

## Q-001 · What is the purpose, domain, and target user of web2-lab?
- **Status:** answered 2026-11-26
- **Blocks:** domain modelling, core features, architecture
- **Who answers:** user
- **Proposed answer:** P29: Code review automat pe webhook + portofoliu.
- **Answer:** Proiectul P29 implementează un sistem de code review automat declanșat prin webhook-uri GitHub și o platformă de portofoliu/dashboard educațional. Utilizatori țintă: developeri (vizualizează rapoarte de review pe commit/PR, portofoliu public, badge-uri), profesori (dashboard de monitorizare a claselor, semnale de risc, export date) și administratori.
- **Recorded as:** D-001, D-005

## Q-002 · What tech stack, package manager, and build/test commands will be used?
- **Status:** answered 2026-11-26
- **Blocks:** installing dependencies, running tests, build scripts
- **Who answers:** user
- **Proposed answer:** Python 3.12+, FastAPI, SQLAlchemy, Alembic, PostgreSQL, Redis + RQ, Docker SDK.
- **Answer:** Stack exclusiv fără Node.js pe server: Python 3.12+, FastAPI, SQLAlchemy, Alembic, PostgreSQL, Redis + RQ (Redis Queue), Docker SDK for Python pentru rularea sandbox-urilor de analiză. Dependențe gestionate prin pip/uv/poetry.
- **Recorded as:** D-001, D-002

## Q-003 · What UI framework and screenshot tool will be configured?
- **Status:** answered 2026-11-26
- **Blocks:** design system implementation, automated UI screenshots
- **Who answers:** user
- **Proposed answer:** Jinja2, HTMX, Tailwind CSS CDN, Chart.js CDN, Playwright Python.
- **Answer:** Interfață web server-rendered bazată pe Jinja2 + HTMX + Tailwind CSS (via CDN) + Chart.js (via CDN pentru grafice de evoluție a calității codului). Capturi automate de ecran pentru verificări vizuale folosind Playwright (Python).
- **Recorded as:** D-001

## Q-004 · What release flow and branching strategy will be followed?
- **Status:** answered 2026-11-26
- **Blocks:** CI/CD and production releases
- **Who answers:** user
- **Proposed answer:** Trunk-based sau feature branch cu PR review și teste automated.
- **Answer:** Dezvoltare pe feature branches cu integrare prin PR-uri verificate prin teste automate; lansări pe branch-ul `main` cu aprobarea utilizatorului.
- **Recorded as:** D-001

## Q-005 · May read-only analysis (secret scan, AST complexity, git diff) run on the worker host under D-002?
- **Status:** answered 2026-12-01
- **Blocks:** moving secret scanning and complexity into the Ephemeral Container; removing the host-side ruff fallback in `app/analyzer/sandbox.py::run_sandbox_analysis`
- **Who answers:** user
- **Context:** D-002 lists „complexitate” among the analyses that must run only in containers, and it rejects running analysis tools via subprocess in the worker. Today `app/worker/tasks.py` runs ruff only in the container. It still parses files on the host (secret scan, `ast.parse` complexity, `git diff --shortstat`), and none of these executes repository code. Separately, the Stage 3 `run_sandbox_analysis` still falls back to running `ruff` via subprocess on the host when Docker is unavailable.
- **Proposed answer:** Allow read-only parsing on the host. Remove the host-side ruff fallback, since it contradicts D-002's rejected option.
- **Answer:** Pure read-only parsing may run on the worker host: `secrets.py` regex + entropy, `ast.parse` complexity and `git diff --shortstat`. External linters and runners (ruff, tests, audit tools) run only inside Ephemeral Containers per D-002. The host-side `ruff` subprocess fallback in `run_sandbox_analysis` is removed: when Docker is unavailable, lint is skipped with a warning.
- **Recorded as:** D-002 (rule edited 2026-12-01)

## Q-006 · Where do per-week commit counts come from (portfolio activity chart, cramming signal)?
- **Status:** answered 2026-12-01
- **Blocks:** Stage 5 portfolio activity chart; the professor's "cramming" risk signal
- **Who answers:** user
- **Context:** The webhook creates one AnalysisJob per push and stores no per-commit data, so the database has no commit counts or commit timestamps today. Options: (a) store each push's `commits[]` count and timestamps from the webhook payload; (b) fetch commit history from the GitHub API (C-005, rate-limited); (c) count analysed pushes instead of commits.
- **Proposed answer:** (a): store push commit counts and timestamps from the webhook in a new table. This needs no extra GitHub calls.
- **Answer:** Store each push's commits (SHA + timestamp) from the webhook in a `CommitEvent` table, deduplicated by (repository, SHA).
- **Recorded as:** D-006


## Q-007 · What exactly is the "cramming" signal: 70% of which commits, within 48h of what?
- **Status:** answered 2026-12-01
- **Blocks:** professor risk signals
- **Who answers:** user
- **Context:** The requested rule is "> 70% of commits in the last 48h". It doesn't say whether the 48h window ends now or at a class deadline (`ClassGroup` has no deadline field), or which total period the 70% is measured against. The CONTEXT.md definition of „Semnal de Risc” (quality decline, unresolved critical vulnerabilities, repeated test failures) also differs from the three requested signals.
- **Answer:** Add an optional `ClassGroup.deadline`. Cramming = more than 70% of a repository's commits fall in the 48 hours before the deadline, or before now when the deadline is null. „Semnal de Risc” in CONTEXT.md now means the three signals: secret detected, zero tests, 48h commit concentration.
- **Recorded as:** D-007


## Q-008 · What does the "zero tests" signal measure while tests are not executed yet?
- **Status:** answered 2026-12-01
- **Blocks:** professor risk signals
- **Who answers:** user
- **Context:** `run_analysis` hardcodes `tests = {passed: 0, failed: 0, total: 0}`, and `enabled_tests` is never used. A "zero tests" signal would therefore flag every repository. Options: run tests in the container first (a separate stage), or define the signal as "no test files detected" (read-only host parsing, allowed by Q-005).
- **Answer:** Run the tests inside the ephemeral `--network=none` container when `enabled_tests` is on (pytest, `npm test`, phpunit) and store real passed/failed/total counts. The zero-tests signal fires when `tests.total == 0`.
- **Recorded as:** D-008


## Q-009 · Portfolio visibility: what is the default, and which projects appear?
- **Status:** answered 2026-12-01
- **Blocks:** Stage 5 public portfolio (`/u/{username}`)
- **Who answers:** user
- **Context:** A new `User` setting is needed for public visibility (404 when off). It is open whether the setting defaults to on or off for existing users, and whether every connected repository is shown or only those marked public per repository.
- **Answer:** `User.portfolio_public` defaults to True (toggle on `/dashboard`, `/u/{username}` returns 404 when off). `Repository.is_public_portfolio` defaults to True and can be toggled per repository.
- **Recorded as:** D-009

## Q-010 · When and how should the dependency Audit run?
- **Status:** open
- **Blocks:** dependency audit results, the critical-CVE score deduction, the vulnerabilities metric
- **Who answers:** user
- **Context:** `Repository.enabled_audit` can be toggled, but `app/worker/tasks.py::run_analysis` never runs `pip-audit` or `npm audit`; the audit counts stay 0. The Ephemeral Container has no network (D-002). The `/docs` guide says Audit is not active yet.

## Q-011 · How do a repository's dependencies get into the Ephemeral Container for tests?
- **Status:** answered 2026-12-03
- **Blocks:** real test counts (D-008), the "zero tests" risk signal (D-007) for repositories with third-party dependencies
- **Who answers:** user
- **Context:** The runner image has pytest but none of a repository's dependencies, and the container has no network (D-002). For web2-lab at `853ce17`, pytest exits 4 (`ModuleNotFoundError: fastapi` in `conftest.py`) and the counts are recorded as 0. The same container configuration with `requirements.txt` preinstalled in a temporary image gave 167 passed (2026-12-03).
- **Proposed answer:** Add a separate install step: an Ephemeral Container with network that only installs prebuilt packages (pip `--only-binary=:all:`, npm `--ignore-scripts`) into a per-job volume, then run the tests with `--network=none` and that volume read-only. Report "tests could not run" separately from zero tests. Needs a D-002 review, because a container would have network access.
- **Answer:** Approved as proposed: a separate prebuilt-only install step with network access, then offline test execution, and "tests could not run" distinct from "no tests".
- **Recorded as:** D-012, D-013

## Q-012 · Should PHP (Composer) and pyproject-only dependencies be installed for tests?
- **Status:** open
- **Blocks:** test results for PHP repositories with packages, and Python repositories without requirements.txt
- **Who answers:** user
- **Context:** D-012 installs only from `requirements.txt` and `package.json`. Installing a project from `pyproject.toml` builds it, which runs repository code. Composer was not part of the Q-011 answer.

## Q-013 · Where does the analysis worker run when the web app is on Render?
- **Status:** open
- **Blocks:** analyses on the deployed app (jobs stay QUEUED until a worker takes them)
- **Who answers:** user
- **Context:** `render.yaml` deploys the web app, PostgreSQL and Key Value on the free tier. Render lists no free background worker, and a service gets no Docker daemon, which D-012 requires. Free Postgres expires 30 days after creation; free Key Value is not persisted; free web services sleep after 15 idle minutes (render.com/docs/free, read 2026-12-03).

