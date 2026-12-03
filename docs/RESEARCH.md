# Research: web2-lab compared with existing tools

Facts about other products come from their public pages, read on 2026-12-03. Prices and plans
change; check the linked page before quoting them. "Not stated" means the pages read did not
say, not that the product lacks it.

## Comparison

| | web2-lab | SonarQube | Codacy | Code Climate / Qlty | GitHub Actions |
|---|---|---|---|---|---|
| What it is | Review and portfolio platform for courses | Code analysis platform | Cloud code quality app | Code quality CLI and cloud review (Qlty) | General CI/CD platform |
| Hosting | Own server + own worker | Cloud, or self-managed Server and free Community Build | SaaS; self-hosted docs exist | Local CLI; cloud review | GitHub-hosted or self-hosted runners |
| Where analysis runs | Ephemeral containers on our worker | Integrated with CI / DevOps platforms | Codacy's AWS infrastructure | Locally (CLI) or Qlty's cloud | Fresh virtual machine per run, or own runner |
| Languages | Python (lint, complexity); tests for Python, JS, PHP | 35+ on the Cloud Team plan | 49 | 70+ analyzers through plugins | Whatever the workflow installs |
| Runs the project's tests | Yes | Not stated | Coverage upload; running tests not stated | Imports coverage reports; running tests not stated | Yes, as workflow steps |
| Pull request feedback | Comment with score and deltas | Checks each merge/pull request | PR feedback and merge gates (paid plans) | PR pass/fail statuses and comments | Whatever the workflow posts |
| Secret detection | Regex + entropy, partial hashes only | Secrets in the language list; details not read | In the free Developer tier | Not stated specifically | Not built into the concept pages read |
| Teacher dashboard | Classes, risk signals, export | Not stated | Not stated | Not stated | Not stated |
| Cost entry point | Free tier hosting | Free for public OSS; Team from $34/month | Free developer tier; Team from $18/dev/month yearly | CLI free | Free standard runners for public repositories |

## Notes per tool

- **SonarQube.** Mature, with far more languages and rules. Sources:
  <https://www.sonarsource.com/plans-and-pricing/>,
  <https://docs.sonarsource.com/sonarqube-community-build/>
- **Codacy.** Needs no pipeline for scanning; strong PR integration. Its pricing page says
  on-premise Git is unsupported while its docs describe a self-hosted installation; we did not
  resolve this. Sources: <https://www.codacy.com/pricing>, <https://docs.codacy.com/>
- **Code Climate / Qlty.** <https://codeclimate.com/> now presents a different product. A notice
  on <https://qlty.sh/> refers to workspaces migrated from Code Climate; we infer, but the page
  does not state, that Qlty succeeds Code Climate Quality.
- **GitHub Actions.** Not a review product: it can run the same linters and tests, but scoring,
  history, portfolios and class views must be built on top. Sources:
  <https://docs.github.com/en/actions/get-started/understand-github-actions>,
  <https://docs.github.com/en/billing/concepts/product-billing/github-actions>

## What web2-lab is for, and what it is not

It targets one gap in this comparison: a course setting where a professor needs per-student
signals (secrets, missing or broken tests, last-minute work) and students get a public record
of their projects. It does not compete on rule depth or language coverage; a team that needs
those should use one of the tools above.

## Technical choices

| Choice | Why | Alternative rejected, and its cost |
|---|---|---|
| **FastAPI** with Jinja2 + HTMX | One Python codebase; typed request handling; server-rendered pages with small interactive updates (D-001) | A React/Node single-page app: a second runtime and build chain for mostly static views |
| **RQ on Redis** | A webhook must be answered quickly while analysis takes longer; RQ gives retries and scheduling in plain Python, and Redis also serves sessions, idempotency keys and the badge cache (D-003) | Celery: more configuration than one job type needs. Running in the web process: slow webhooks and lost jobs |
| **Docker containers with no network** | Student code is untrusted: no network, non-root, no capabilities, read-only, limited resources (D-012) | Subprocesses on the host: unacceptable. A CI service: less control over isolation and results |
| **Separate install container** | Tests need dependencies, but repository code must not reach the network: only a rebuilt manifest and prebuilt packages go in (D-012) | Network during tests (code could exfiltrate); no installation (tests never run) |
| **PostgreSQL** | Relational history of repositories, jobs and findings; JSON column for metrics | SQLite: unsuitable for a web app and worker on different machines |

Accepted trade-offs: Docker isolation shares the host kernel (weaker than a virtual machine);
the free hosting tier has no Docker, so the worker runs elsewhere.
