# Patterns — web2-lab

<!-- graffino-agentic:begin v1 -->
> How we build things here. Copy only `approved` entries. `candidate` = seen once or
> not yet confirmed; agents add these freely. Promotion needs the user's OK.
<!-- graffino-agentic:end -->

## Index
- PATTERN-001 · Isolated in-memory SQLite fixture with StaticPool for testing · candidate
- PATTERN-002 · Webhook idempotency and stale job cancellation via Redis and DB state · candidate
- PATTERN-003 · Ephemeral Docker sandbox configuration with zero network and dropped capabilities · candidate
- PATTERN-004 · Worker error classification and cancellation checkpoints for a Job de Analiză · candidate
- PATTERN-005 · GitHub REST calls tested through httpx.MockTransport · candidate
- PATTERN-006 · Server-rendered pages: page_user/page_role dependencies and HTMX partial toggles · candidate
- PATTERN-007 · DESIGN.md tokens as CSS variables mapped to Tailwind color names · candidate
- PATTERN-008 · HTMX dialog: native dialog element, partial always answers 200, plain form POST with redirect · candidate

---

## PATTERN-001 · Isolated in-memory SQLite fixture with StaticPool for testing
- **Status:** candidate
- **Date:** 2026-11-29
- **How:** Se creează un engine SQLAlchemy cu URL-ul `sqlite:///:memory:`, `connect_args={"check_same_thread": False}` și `poolclass=StaticPool`. În fixture-ul de test se deschide o conexiune și o tranzacție cu rollback la final pentru a asigura izolarea completă a testelor. Se suprascriu dependințele `get_db` și `get_settings` ale aplicației FastAPI prin `app.dependency_overrides`.
- **Example:** Vezi `tests/conftest.py`, `tests/test_health.py` și `tests/test_models.py`.
- **Source:** agent · confidence high

## PATTERN-002 · Webhook idempotency and stale job cancellation via Redis and DB state
- **Status:** candidate
- **Date:** 2026-11-29
- **How:** La primirea fiecărui webhook, antetul `X-GitHub-Delivery` este verificat atomic în Redis cu `SET delivery:<uuid> 1 NX EX 86400`. Dacă cheia există deja, se returnează `200 OK` imediat fără a duplica procesarea. La fiecare push/PR nou pe o ramură, joburile anterioare din DB aflate în stările `QUEUED` sau `RUNNING` sunt marcate `CANCELLED`, cheia `job:cancel:<id>` este setată în Redis, iar containerul Docker activ este oprit forțat prin apelul `docker kill`.
- **Example:** Vezi `app/api/webhooks.py`, `app/worker/redis.py`, `app/analyzer/docker.py` și `tests/test_webhooks.py`.
- **Source:** agent · confidence high

## PATTERN-003 · Ephemeral Docker sandbox configuration with zero network and dropped capabilities
- **Status:** candidate
- **Date:** 2026-11-29
- **How:** Containerele de analiză sunt configurate prin Docker SDK cu `network_disabled=True`, `read_only=True`, `cap_drop=["ALL"]`, `user="1000:1000"`, limite stricte de CPU (1 core) și memorie (512MB), limită de 64 PID-uri și un tmpfs izolat pe `/tmp`. Codul analizat este montat exclusiv cu `mode="ro"`. La finalizarea analizei sau la expirarea timeout-ului, containerul este distrus forțat.
- **Example:** Vezi `app/analyzer/sandbox.py`, `docker/runner/Dockerfile` și `tests/test_sandbox.py`.
- **Source:** agent · confidence high

## PATTERN-004 · Worker error classification and cancellation checkpoints for a Job de Analiză
- **Status:** candidate
- **Date:** 2026-12-01
- **How:** Task-ul RQ (`run_analysis`) clasifică erorile în două tipuri. Erorile de infrastructură (daemon Docker indisponibil, excepții din modulul `docker`) se transformă în `TransientInfrastructureError`; worker-ul face rollback, readuce jobul în `QUEUED` și re-ridică excepția, ca să se aplice `TRANSIENT_RETRY_POLICY`. Orice altă eroare (repo sau cod) marchează jobul `FAILED` și task-ul returnează normal, deci RQ nu reîncearcă. Flag-ul Redis `job:cancel:<id>` se verifică la start, după clone, în timpul rulării containerului (`docker kill`), înainte de commit-ul `COMPLETED` (cu rollback, ca scorul unui job anulat să nu fie salvat) și înainte de comentariul PR. Coloanele JSON se reasignează cu un dict nou, nu se modifică in-place.
- **Example:** Vezi `app/worker/tasks.py`, `app/analyzer/sandbox.py::run_container_command` și `tests/test_worker_and_pr.py`.
- **Source:** agent · confidence medium

## PATTERN-005 · GitHub REST calls tested through httpx.MockTransport
- **Status:** candidate
- **Date:** 2026-12-01
- **How:** Codul de producție nu are scurtături pentru teste (fără `APP_ENV == "testing"` și fără token-uri `mock_`). Testele înlocuiesc `httpx.Client` din modulul testat cu o fabrică ce construiește un client real cu `transport=httpx.MockTransport(handler)`. Handler-ul înregistrează cererile, așa că testele verifică metoda, path-ul, antetul `Authorization` și corpul trimis (de ex. că niciun secret în clar nu ajunge în comentariu, conform D-004).
- **Example:** Vezi fixture-ul `github_api` din `tests/test_worker_and_pr.py`.
- **Source:** agent · confidence medium

## PATTERN-006 · Server-rendered pages: page_user/page_role dependencies and HTMX partial toggles
- **Status:** candidate
- **Date:** 2026-12-01
- **How:** Paginile HTML folosesc `page_user` (un vizitator anonim primește `303` către `/auth/github/login`) și `page_role(*roles)` (`403` pentru un rol nepermis, D-005), definite în `app/web/deps.py`. Un comutator e un `<button role="switch" aria-checked hx-post hx-swap="outerHTML">`; ruta POST schimbă flag-ul și returnează doar partialul (`templates/partials/`), nu pagina întreagă. Câmpurile comutabile vin dintr-o listă albă (`TOGGLES`), iar un câmp necunoscut primește 404.
- **Example:** Vezi `app/web/dashboard.py`, `app/templates/partials/toggle.html` și `tests/test_dashboard_and_admin.py`.
- **Source:** agent · confidence medium

## PATTERN-007 · DESIGN.md tokens as CSS variables mapped to Tailwind color names
- **Status:** candidate
- **Date:** 2026-12-01
- **How:** `base.html` definește token-urile din DESIGN.md ca variabile CSS pe `:root`: valorile light, apoi valorile dark proprii sub `prefers-color-scheme: dark`. `tailwind.config` mapează fiecare token la un nume de culoare Tailwind (`app`, `surface`, `ink`, `muted`, `subtle`, `success`, `warning`, `danger`, `accent`), deci template-urile nu conțin hex-uri brute, iar Chart.js citește aceleași variabile prin `getComputedStyle`.
- **Example:** Vezi `app/templates/base.html` și `app/templates/repo_detail.html`.
- **Source:** agent · confidence medium

## PATTERN-008 · HTMX dialog: native dialog element, partial always answers 200, plain form POST with redirect
- **Status:** candidate
- **Date:** 2026-12-03
- **How:** Un dialog folosește elementul nativ `<dialog>` deschis cu `showModal()`; conținutul se încarcă prin `hx-get` într-un partial. Ruta partialului răspunde cu 200 și când un serviciu extern pică (HTMX nu inserează răspunsurile de eroare). Acțiunea din dialog e un formular POST obișnuit care redirecționează cu `303` înapoi la pagină, unde un mesaj arată rezultatul. Din browser vine doar identificatorul; restul datelor se citesc pe server de la sursă (regula din `app/services/repositories.py`, folosită și de API).
- **Example:** Vezi `app/web/dashboard.py`, `app/templates/dashboard.html`, `app/templates/partials/connect_list.html` și `tests/test_connect_ui.py`.
- **Source:** agent · confidence medium

