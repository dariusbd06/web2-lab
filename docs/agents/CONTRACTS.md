# Contracts — web2-lab

<!-- graffino-agentic:begin v1 -->
> Promises across a boundary. **Provided:** this repo owns the contract; the text
> lives here only. **Consumed:** a link to the provider's entry plus the fields this
> repo relies on. **External:** what we rely on from a third-party service.
> Changing a provided contract is a PROPOSAL (AGENTS.md → The gate) and the plan
> lists the consumers' files too. Status: `approved` · `proposed` · `superseded-by`.
<!-- graffino-agentic:end -->

## Index
- C-001 · GitHub Webhook Ingestion API · provided
- C-002 · GitHub OAuth Callback API · provided
- C-003 · Cached SVG Quality Badge API · provided · _superseded-by C-006_
- C-004 · Class Performance Export API (CSV & JSON) · provided
- C-006 · Cached SVG Badge API (per badge type) · provided
- C-005 · GitHub REST API (Webhooks, Checks, PR Comments) · external

---

## Provided

### C-001 · GitHub Webhook Ingestion API
- **Status:** approved
- **Interface:** `POST /api/webhooks/github`
- **Consumers:** GitHub Webhook service (trims `push`, `pull_request`, `ping`)
- **Shape:** 
  - Headers: `X-GitHub-Delivery: <uuid>`, `X-GitHub-Event: <event>`, `X-Hub-Signature-256: sha256=<hex>`
  - Body: JSON payload conform evenimentelor GitHub
  - Response: `202 Accepted` (`{"status": "queued", "delivery_id": "...", "job_id": "..."}`) sau `200 OK` (pentru `ping`), `400 Bad Request` (payload invalid), `401 Unauthorized` (semnătură HMAC invalidă).
- **Rules:** Validare strictă HMAC-SHA256 per repo secret; verificare idempotență pe `X-GitHub-Delivery`; anulare job-uri anterioare pe același branch la push nou.
- **Evidence:** `app/api/webhooks.py`, decizia D-003.
- **Source:** user · confidence high

### C-002 · GitHub OAuth Callback API
- **Status:** approved
- **Interface:** `GET /auth/github/callback`
- **Consumers:** Browser utilizator redirectat de GitHub OAuth
- **Shape:**
  - Query params: `code=<auth_code>`, `state=<csrf_state>`
  - Response: `302 Found` (redirect către dashboard cu sesiune cookie securizată HttpOnly, SameSite=Lax).
- **Rules:** Validare CSRF via `state`; schimb token cu GitHub OAuth; salvare/sincronizare profil utilizator și token acces.
- **Evidence:** `app/auth/router.py`, decizia D-005.
- **Source:** user · confidence high

### C-003 · Cached SVG Quality Badge API
- **Status:** superseded-by C-006
- **Interface:** `GET /badges/{repo_owner}/{repo_name}.svg?metric={score|lint|tests}`
- **Consumers:** README.md sau site-uri externe (browsere, GitHub markdown)
- **Shape:**
  - Response: `200 OK`, `Content-Type: image/svg+xml`, antete `Cache-Control: public, max-age=300`.
  - Body: SVG vectorial reprezentând scorul calității (verde/galben/roșu).
- **Rules:** Generat dinamic și cache-uit în Redis (TTL 5 minute); nu necesită autentificare.
- **Evidence:** `app/api/badges.py`.
- **Source:** user · confidence high

### C-004 · Class Performance Export API (CSV & JSON)
- **Status:** approved
- **Interface:** `GET /api/classes/{class_id}/export?format={csv|json}`
- **Consumers:** Dashboard profesor, unelte externe de analiză didactică
- **Shape:**
  - Query params: `format: csv | json`
  - Response: `200 OK`, `Content-Type: text/csv` sau `application/json`, `Content-Disposition: attachment; filename="class_{id}_report.{ext}"`.
- **Rules:** Acces permis exclusiv profesorilor asignați clasei sau administratorilor; include metrici medii per student, semnale de risc și număr de alerte.
- **Evidence:** `app/api/classes.py`.
- **Source:** user · confidence high

### C-006 · Cached SVG Badge API (per badge type)
- **Status:** approved
- **Interface:** `GET /api/badges/{owner}/{repo}/{badge_type}.svg`, `badge_type ∈ {quality, tests, vulnerabilities, last-scan}`
- **Consumers:** README.md sau site-uri externe (browsere, GitHub markdown); portofoliul public `/u/{username}`
- **Shape:**
  - Response: `200 OK`, `Content-Type: image/svg+xml`, `Cache-Control: public, max-age=300`, `ETag: "<sha256-prefix>"`. Cu `If-None-Match` egal cu ETag-ul curent: `304 Not Modified`.
  - Body: badge SVG stil shields.io (etichetă + valoare), colorat după status (success / warning / danger / muted).
  - Repository necunoscut sau inactiv, ori `badge_type` necunoscut: `404 Not Found` cu un badge SVG „not found” în body.
  - Repository fără Job de Analiză finalizat: `200 OK` cu valoarea „no data” (culoare muted).
- **Rules:** Fără autentificare. SVG-ul generat este cache-uit în Redis (TTL 300s) sub `badge:{owner}/{repo}:{badge_type}`; cheile repository-ului se șterg când un Job de Analiză al acestuia ajunge `COMPLETED`.
- **Evidence:** `app/api/badges.py`, `app/services/badges.py`.
- **Source:** user · confidence high
- **Confirmed:** 2026-12-01

## Consumed

## External

### C-005 · GitHub REST API (Webhooks, Checks, PR Comments)
- **Status:** approved
- **Interface:** GitHub REST API v3 / v4 (`https://api.github.com`)
- **Evidence:** `app/services/github.py`
- **We rely on:** 
  - `POST /repos/{owner}/{repo}/hooks` (creare automată webhook)
  - `POST /repos/{owner}/{repo}/issues/{issue_number}/comments` (comentarii automate pe PR)
  - `GET /repos/{owner}/{repo}/tarball/{ref}` (descărcare arhivă cod pentru analiză)
- **Known quirks:** Rate limiting (5000 req/h pentru token utilizator); necesită gestionare `Retry-After` și cache pe cereri frecvente.
- **Source:** docs · confidence high
