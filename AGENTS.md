# AGENTS.md — web2-lab

<!-- graffino-agentic:begin v1 -->
## How we work here

**Before any work:** `git fetch --all --prune`, then `git pull --ff-only`. Stop on a
non-fast-forward or on uncommitted changes you did not make.

**Always load** (indexes; open the entry, or its topic file, before you rely on it):
`docs/agents/DECISIONS.md`, `docs/agents/PATTERNS.md`,
`docs/agents/CONTRACTS.md`, `docs/agents/OPEN-QUESTIONS.md`, `CONTEXT.md`.

**Load on demand:**

| When | Load |
|---|---|
| You rely on an entry | the entry, or its topic file under `docs/agents/<kind>/` |
| Structural work | `docs/agents/ARCHITECTURE.md` |
| Old code or a past decision needs explaining | `docs/agents/DECISIONS-SUPERSEDED.md`, `PATTERNS-SUPERSEDED.md` (never obeyed) |
| UI work | `docs/design/DESIGN.md`, `docs/design/registry.yaml` |

**Flow:** a change to more than a few lines, or one with a design choice, starts with
`/plan`. The approved plan runs with `/build`. Small fixes go straight to build, with
tests first where tests exist.

### The gate
Ask yourself: **does this change something already approved?**
- **Do, then report:** add a `candidate` pattern; add or answer an open question
  (only with an answer the user gave); write a `Proposed answer` the evidence
  supports (the question stays `investigating` until the user confirms it); fix a
  typo, link or moved path; code that follows the approved entries.
- **Propose and wait:** change, supersede or delete an `approved` pattern or
  decision; promote `candidate → approved`; add a decision; code that contradicts an
  entry. Use this shape, then stop:

```text
PROPOSAL: <add-decision | change | supersede | promote | delete>
- Existing: <ID and what it says, or "none">
- Proposed: <the new rule>
- Why now: <what changed>
- Impact: <files that follow the old rule>
- If approved: <old ID> → superseded-by <new ID> (kept, not deleted)
```
Before you propose, check `docs/agents/REJECTED.md`: never re-propose a rejected item
without new evidence. A rejected proposal is added there with the reason.

### Hard rules
- Build only from `approved` entries. Unanswered means out of scope: record a Q-,
  never invent a value, a requirement or a behaviour.
- Add nothing nobody asked for. Note it as a suggestion instead.
- Build the smallest change that meets the approved criteria, reusing existing code.
  A new abstraction, dependency, configuration option, extension point or broad
  refactor needs a concrete reason today. Never at the cost of tests or error handling.
- Tests first where the repo has tests. Never change what an existing test asserts
  to make code pass; an assertion you think is wrong goes to the user.
- Never write a secret, token, password or personal data into a file, commit or log.
- Never push, tag, release, or deploy without the user's go for that action.
- When you cite past work, label the intent: **replicate** (only for an `approved`
  pattern) or **for awareness only**. History is not a template.
- The code wins over any document. When they disagree, say so and fix the document.
- Report honestly: a failed check is reported with its output; a skipped step is
  named with its reason.

### Ledger rules
- IDs are one sequence per kind in this repo: `D-`, `PATTERN-`, `C-`, `Q-`. Never renumber.
- A provided contract (C-) lives here only; consumers link to it. Changing one is a
  PROPOSAL, and the plan names the consumer files too.
- Superseded entries stay (`status: superseded-by <ID>`) so old code stays explainable.
  Their index lines live in `DECISIONS-SUPERSEDED.md` / `PATTERNS-SUPERSEDED.md`, not
  in the always-loaded indexes; the lint (`--fix`) moves them.
- After any ledger change: `python3 docs/agents/tools/ledger-lint.py --fix` (next free
  ID: `--next D`). It must pass.
- **Confirmed:** when the user confirms an entry in a plan, set `- **Confirmed:** <date>`
  on it. Any edit to an entry removes its Confirmed line.
- A new reusable practice becomes a `candidate` pattern in the same session.
- A settled constraint becomes a decision PROPOSAL in the same session.
<!-- graffino-agentic:end -->

## 1. What this repo is
`web2-lab` (Proiect P29) este o platformă de code review automatizat pe webhook-uri GitHub
și portofoliu/dashboard didactic. Sistemul analizează automat calitatea codului la push/PR
într-un mediu complet izolat (containere Docker efemere fără acces la rețea), oferă badge-uri
SVG cache-uite, pagini publice de portofoliu pentru developeri și dashboarduri agregate cu
semnale de risc pentru profesori.

## 2. Stack and commands
Python 3.12+ (FastAPI, SQLAlchemy, Alembic, PostgreSQL, Redis + RQ, Jinja2, HTMX, Tailwind CDN, Chart.js CDN, Docker SDK for Python, Playwright). Fără runtime Node.js pe server (D-001).

```bash
# Ledger check
python3 docs/agents/tools/ledger-lint.py

# Install dependencies
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Run database migrations
alembic upgrade head

# Run web server
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Run background worker
python3 -m app.worker.runner

# Run tests
pytest tests/ -v

# Run linting and type checking
ruff check app/ tests/
mypy app/

# UI mocks + screenshots (Playwright; rewrites docs/design/mocks and screens)
# One-time: .venv/bin/playwright install --with-deps chromium
WEB2LAB_UI=1 .venv/bin/pytest tests/test_ui_screenshots.py
```

## 3. Layout
- `.claude/` — unelte și skill-uri locale `/plan` și `/build`, agenți `planner` și `builder`.
- `app/` — codul sursă backend FastAPI (api, auth, analyzer, db, models, templates, static, worker).
- `docker/` — Dockerfile și scripturi pentru imaginea runner-ului efemer de analiză.
- `docs/agents/` — knowledge ledger (decizii, pattern-uri, contracte, arhitectură, întrebări deschise).
- `docs/design/` — guardrails design, registry.yaml, mocks HTML și screens PNG.
- `tests/` — suite de teste automate (unit, integration, e2e, ui screenshots).

## 4. Rules for this repo
- Niciodată nu rula cod descărcat din repository-urile utilizatorilor pe mașina gazdă; folosește exclusiv containerul Docker efemer izolat (D-012).
- Nu stoca niciodată secrete în clar în baza de date; salvează doar tipul, fișierul, linia și hash-ul parțial (D-004).
- Orice webhook trebuie validat prin semnătură HMAC și procesat idempotent (D-003).

## 5. Release
Branch `main` sincronizat cu `origin/main` pe GitHub. Lansările și modificările structurale majore necesită aprobarea explicită a utilizatorului.

## 6. Definition of done
- `python3 docs/agents/tools/ledger-lint.py` trece fără erori.
- `pytest tests/ -v` trece complet.
- `ruff check app/ tests/` trece curat.
- Modificările de UI au capturi de ecran light și dark comparate cu specificațiile din `docs/design/DESIGN.md`.
- Noile practici reutilizabile sunt notate ca și pattern-uri candidate, iar întrebările noi sunt înregistrate în `docs/agents/OPEN-QUESTIONS.md`.
