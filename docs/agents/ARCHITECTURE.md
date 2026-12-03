# Architecture — web2-lab

<!-- graffino-agentic:begin v1 -->
> How this repo is built, generated from the code at backfill and kept current by
> whoever changes the structure. The code wins: when this page is wrong, fix it.
<!-- graffino-agentic:end -->

## Overview
P29 este o platformă de code review automatizat declanșat prin webhook-uri GitHub și o aplicație de portofoliu / dashboard didactic.
Serverul web (FastAPI) primește evenimentele webhook, verifică semnătura HMAC, asigură idempotența și trimite job-uri în coada Redis (RQ).
Worker-ul RQ gestionează ciclul de viață al analizelor, descărcând codul și rulând containere Docker efemere complet izolate (`--network=none`, limite CPU/RAM/PID).
Rezultatele analizelor (lint, teste, complexitate, vulnerabilități dependențe, detecție secrete) sunt persistate în PostgreSQL și servite prin Jinja2 + HTMX.

```text
[ GitHub Webhooks / Users ]
            │
            ▼
   ┌──────────────────┐
   │  FastAPI Server  │ ◄─── (Jinja2 + HTMX + Tailwind + Chart.js)
   └────────┬─────────┘
            │ Enqueue job / Check HMAC
            ▼
   ┌──────────────────┐
   │   Redis + RQ     │ ◄─── (Job Queue, Idempotency, Heartbeats)
   └────────┬─────────┘
            │ Dispatch
            ▼
   ┌──────────────────┐
   │    RQ Worker     │
   └────────┬─────────┘
            │ Docker SDK for Python
            ▼
   ┌──────────────────────────────────────────────┐
   │ Ephemeral Docker Sandbox Container           │
   │  - --network=none                            │
   │  - Strict CPU (1 core) & RAM (512MB) limits │
   │  - No host execution                         │
   │  - Tools: Ruff/Flake8/ESLint/Bandit/Entropy │
   └──────────────────────────────────────────────┘
            │ Results
            ▼
   ┌──────────────────┐
   │ PostgreSQL DB    │
   └──────────────────┘
```

## Parts
| Part | Path | Responsibility | Talks to |
|---|---|---|---|
| Web Server | `app/main.py`, `app/api/` | HTTP routing, validare webhook HMAC, autentificare OAuth GitHub, servire pagini Jinja2/HTMX | PostgreSQL, Redis, GitHub API |
| Database Layer | `app/db/`, `app/models/` | Definire schemă ORM (SQLAlchemy), migrații (Alembic) | PostgreSQL |
| Worker & Scheduler | `app/worker/` | Procesare asincronă a analizelor, management cozi RQ, heartbeat | Redis, Docker Engine, PostgreSQL |
| Analysis Orchestrator | `app/analyzer/` | Izolare container efemer, montare volum temporar read-only cod, execuție linters/teste | Docker SDK, `docker.sock` |
| Security & Secrets Engine | `app/analyzer/secrets.py` | Detectare regex token-uri + calcul entropie Shannon; hashing parțial | Analyzer |
| Portfolio & Dashboard UI | `app/web/`, `app/templates/` | Pagină portofoliu developer, badge-uri SVG, dashboard profesor, grafice Chart.js | Utilizatori prin browser |

## Data flow
1. **GitHub Webhook Push / PR Event:**
   - GitHub trimite `POST /api/webhooks/github` cu semnătură `X-Hub-Signature-256`.
   - FastAPI verifică HMAC cu secretul repo-ului și verifică unicitatea `X-GitHub-Delivery` în Redis.
   - Dacă există deja un job activ sau în așteptare pentru același `repo_id` și `branch`, se anulează job-ul vechi (dacă un container Docker rulează, se apelează `docker kill`).
   - Se creează o înregistrare `AnalysisJob` cu status `QUEUED` în PostgreSQL și se publică job-ul în Redis RQ.
   - FastAPI răspunde imediat cu `202 Accepted`.

2. **Execuție Analiză (Worker):**
   - Worker-ul preia job-ul din Redis și marchează statusul `RUNNING` în DB.
   - Worker-ul descarcă arhiva commit-ului prin GitHub API într-un director temporar securizat.
   - Creează un container Docker efemer din imaginea standard `web2-lab-runner`, montând codul:
     - Parametri: `--network=none`, `--cpus=1.0`, `--memory=512m`, `--pids-limit=64`, `--read-only`, timeout 120s.
   - Containerul execută linting și teste fără rețea. Înaintea testelor, un container separat cu rețea instalează doar pachete prebuilt dintr-un manifest reconstruit, fără codul repository-ului (D-012, `app/analyzer/deps.py`). Complexitatea se calculează prin parsare pe gazdă; auditul dependențelor nu rulează încă (Q-010).
   - Worker-ul scanează fișierele pentru secrete (regex + Shannon entropy), fără a stoca secrete în clar.
   - Rezultatele structurate (erori, avertismente, scor calitate, durată) sunt salvate în PostgreSQL.
   - Dacă evenimentul a fost pe un PR și configurarea permite, worker-ul postează un sumar ca și comentariu pe PR via GitHub API.

3. **Vizualizare Portofoliu & Dashboard Profesor:**
   - Ghidul pentru utilizatori este la `/docs` (public, `app/web/docs.py`, afișează `APP_URL` ca adresă de webhook); referința Swagger este la `/api-docs`, doar cu `APP_DEBUG`.
   - Developerul folosește `/dashboard`: conectare repository din dialog (`app/services/repositories.py`, comun cu API-ul), repository-uri conectate, comutatoare de verificări și vizibilitate, istoric per commit, delte și grafice Chart.js (scor, complexitate, teste).
   - Portofoliul public `/u/{username}` (404 când `portfolio_public` este oprit, D-009): proiecte publice, tech stack detectat, commit-uri pe săptămână (din `CommitEvent`, D-006) și Badge-uri SVG (C-006).
   - Profesorul accesează `/classes` și `/classes/{class_id}`: studenți, repository-uri cu Semnale de Risc (D-014) și export CSV/JSON (C-004).
   - Adminul accesează `/admin`: roluri utilizatori și monitorizarea joburilor active sau blocate.

## State and storage
| What | Where | Owner | Notes |
|---|---|---|---|
| Utilizatori, Roluri, Repo-uri | PostgreSQL (`users`, `repositories`) | SQLAlchemy | Stochează conturi GitHub, roluri (dev, prof, admin), secrete webhook |
| Job-uri și Rapoarte de Analiză | PostgreSQL (`analysis_jobs`, `analysis_findings`) | SQLAlchemy | Istoric complet per commit, scoruri, metrici, secrete hashed parțial |
| Activitate commit-uri | PostgreSQL (`commit_events`) | Webhook | Un rând per commit din push, unic pe (repository, SHA) (D-006) |
| Badge-uri SVG | Redis `badge:{owner}/{repo}:{type}` | `app/services/badges.py` | TTL 300s, invalidate la finalizarea unei analize (C-006) |
| Cozi, Idempotență, Heartbeat | Redis | Redis / RQ | Stochează chei de idempotență `delivery:<id>`, lock-uri de anulare și coada RQ |
| Arhive temporare de cod | `/tmp/analyses/{job_id}` | Worker | Șterse imediat (`shutil.rmtree`) după finalizarea analizei |

## Configuration
| Name | Where set | Used by | Notes |
|---|---|---|---|
| `GITHUB_REDIRECT_URI`, `RENDER_EXTERNAL_URL`, `PORT` | Environment | OAuth, URL-uri publice, `app/serve.py` | Pe Render: `render.yaml`; callback implicit `<url public>/auth/github/callback` |
| `APP_URL` | Environment (`.env`) | Webhook GitHub, ghidul `/docs` | Adresa publică; implicit `APP_HOST:APP_PORT` (ghidul: adresa cererii) |
| `DATABASE_URL` | Environment (`.env`) | SQLAlchemy / Alembic | Adresă conexiune PostgreSQL |
| `REDIS_URL` | Environment (`.env`) | RQ, Caching | Adresă conexiune Redis |
| `GITHUB_CLIENT_ID` | Environment (`.env`) | OAuth Router | ID aplicație GitHub OAuth |
| `GITHUB_CLIENT_SECRET` | Environment (`.env`) | OAuth Router | Secret aplicație GitHub OAuth |
| `WEBHOOK_SECRET_GLOBAL` | Environment (`.env`) | Webhook Router | Secret fallback pentru semnături |
| `DOCKER_RUNNER_IMAGE` | Environment (`.env`) | Docker Orchestrator | Imagine de analiză izolată |
| `CONTAINER_CPU_LIMIT` | Environment (`.env`) | Docker Orchestrator | Default: 1.0 core |
| `CONTAINER_MEM_LIMIT` | Environment (`.env`) | Docker Orchestrator | Default: 512m |
| `ANALYSIS_TIMEOUT_SECONDS` | Environment (`.env`) | Docker Orchestrator | Default: 120s |

## Build, deploy, runtime
- **Runtime:** Python 3.12+ rulând FastAPI prin Uvicorn și worker RQ rulând separat (`python3 -m app.worker.runner`, cu scheduler).
- **Baza de date & Cache:** PostgreSQL 16+ și Redis 7+ (gestionate local sau prin `docker compose`).
- **Sandbox:** Docker daemon local (`/var/run/docker.sock`) accesat securizat de worker.
- **Frontend Assets:** Tailwind CSS și Chart.js livrate prin CDN; HTMX livrat prin CDN/local static.

## Reguli de implementare (audit 2026-12-03)
- Ruff rulează cu `--no-cache --isolated --select E4,E7,E9,F` (D-015); o rulare neterminată este `metrics.lint_status = "could_not_run"`. Auditul dependențelor are `audit_status = "not_run"` (Q-010).
- Worker-ul preia exact SHA-ul cerut (sau `refs/pull/<N>/head`), cu `--depth 2`, doar de la `https://github.com/`; scanările nu urmează linkuri simbolice.
- Webhook-urile cer secretul repository-ului; secretul global verifică doar un `ping` fără repository. State-ul OAuth e legat de browser printr-un cookie HttpOnly.
- `/` servește pagina de start browserelor (JSON pentru alți clienți); `ADMIN_GITHUB_LOGINS` acordă rolul `admin` la login.

## Render
`render.yaml` publică serviciul web (`python -m app.serve`: migrații, apoi `0.0.0.0:$PORT`), PostgreSQL și Key Value pe planul free. Worker-ul cu Docker nu rulează pe Render (Q-013); pornește doar dacă daemonul Docker și imaginea runner sunt disponibile.

## Boundaries
1. **Host vs Sandbox Boundary:** Niciun cod din repository-urile utilizatorilor nu se execută direct pe mașina gazdă (D-002).
2. **Network Boundary:** Containerele care văd codul rulează fără rețea. Doar containerul de instalare are rețea și nu montează codul (D-012).
3. **Secret Storage Boundary:** Secretele găsite sunt reduse la un hash parțial SHA-256 (`[:8]`) și metadata (fișier, linie); conținutul secretului nu este persistat niciodată (D-004).
4. **Tenant Boundary:** Accesul profesorilor este restricționat la clasele asignate (rapoartele studenților doar în citire, D-016); dezvoltatorii își văd doar repo-urile proprii; portofoliile publice expun doar scoruri și metrici agregate, fără detalii interne sensibile.
