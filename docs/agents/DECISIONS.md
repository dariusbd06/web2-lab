# Decisions — web2-lab

<!-- graffino-agentic:begin v1 -->
> Constraints the code must obey. Status: `approved` (obey) · `proposed` (do not
> build on it) · `superseded-by <ID>` (kept to explain old code).
> Adding or changing an entry needs the user's OK (AGENTS.md → The gate).
<!-- graffino-agentic:end -->

## Index
- D-001 · Server stack: Python 3.12+, FastAPI, SQLAlchemy, PostgreSQL, Redis + RQ, Jinja2/HTMX (no Node.js on server)
- D-002 · Execution isolation: ephemeral Docker containers with strict resource limits and disabled network
- D-003 · Webhook processing: HMAC-SHA256 signature, idempotency, bounded concurrency, cancellation of obsolete jobs
- D-004 · Secrets detection: regex + Shannon entropy, partial hash storage (first 8 hex chars), never store plain secrets
- D-005 · Role-based access control: developer, profesor, admin

---

## D-001 · Server stack: Python 3.12+, FastAPI, SQLAlchemy, PostgreSQL, Redis + RQ, Jinja2/HTMX (no Node.js on server)
- **Status:** approved
- **Date:** 2026-11-26
- **Rule:** Serverul web și serviciile backend folosesc exclusiv Python 3.12+ (FastAPI, SQLAlchemy, Alembic, PostgreSQL, Redis + RQ, Jinja2, HTMX, Tailwind CDN, Chart.js CDN). Este interzisă rularea unui runtime Node.js direct pe serverul de producție/web.
- **Why:** Elimină dependențele externe complexe de Node pe serverul principal, reduce suprafața de atac și asigură mentenanță simplificată într-un singur ecosistem backend unificat.
- **Rejected:** Arhitectură SPA cu React/Vue/Node.js server; refuzată pentru a păstra stack-ul server-side curat, rapid și bazat pe HTMX.
- **Evidence:** Decizia utilizatorului din cerința P29; AGENTS.md secțiunea 2.
- **Source:** user · confidence high

## D-002 · Execution isolation: ephemeral Docker containers with strict resource limits and disabled network
- **Status:** approved
- **Date:** 2026-11-26
- **Rule:** Niciun fișier descărcat din repository-ul analizat nu se execută direct pe serverul FastAPI sau în worker-ul RQ. Analizele (lint, teste, complexitate, audit) se execută exclusiv în containere Docker efemere gestionate prin Docker SDK for Python, cu `--network=none` în timpul execuției, limite stricte de CPU, RAM, limită de PID-uri, timeout configurabil și `--ignore-scripts` pentru instalarea pachetelor.
- **Why:** Previne execuția de cod malițios, exfiltrarea de date sau atacurile de tip Denial of Service prin dependințe npm/pip compromise sau comenzi injectate în repository.
- **Rejected:** Rularea instrumentelor de analiză direct prin subprocese Python în worker; refuzată din motive critice de securitate și izolare.
- **Evidence:** Cerința Twist P29; docs/agents/ARCHITECTURE.md secțiunea Boundaries.
- **Source:** user · confidence high

## D-003 · Webhook processing: HMAC-SHA256 signature, idempotency, bounded concurrency, cancellation of obsolete jobs
- **Status:** approved
- **Date:** 2026-11-26
- **Rule:** Orice webhook GitHub primit trebuie validat prin semnătura HMAC-SHA256 folosind secretul configurat per repository. Procesarea trebuie să fie idempotentă pe baza antetului `X-GitHub-Delivery`. Dacă sosește un push mai nou pe același repo și branch, orice job de analiză anterior aflat în coadă sau în execuție activă este anulat automat (inclusiv oprirea containerului activ prin `docker kill`). Workerii folosesc heartbeat/TTL în Redis pentru reluarea sau marcarea ca failed a joburilor orfane dacă worker-ul moare.
- **Why:** Garantează integritatea datelor recepționate, evită calcule redundante și risipa resurselor de computație pe commit-uri vechi, și previne blocarea cozilor.
- **Rejected:** Procesarea FIFO strictă a fiecărui commit chiar dacă a intervenit un commit mai nou; refuzată deoarece consumă resurse inutile.
- **Evidence:** Specificația tehnică a cozii P29; docs/agents/CONTRACTS.md#C-001.
- **Source:** user · confidence high

## D-004 · Secrets detection: regex + Shannon entropy, partial hash storage (first 8 hex chars), never store plain secrets
- **Status:** approved
- **Date:** 2026-11-26
- **Rule:** Detectarea secretelor în cod se face prin combinarea potrivirii de modele (regex pentru token-uri cunoscute: GitHub, AWS, Stripe, Slack, chei private) și a calculului de entropie Shannon pe șiruri de caractere suspecte. Secretele detectate NU se stochează niciodată în clar în baza de date și nu se trimit în log-uri; se stochează doar tipul secretului, fișierul, numărul liniei și un hash parțial (primele 8 caractere hexazecimale din SHA-256).
- **Why:** Previne stocarea sau scurgerea accidentală de credențiale în baza de date sau în interfața de raportare.
- **Rejected:** Stocarea secretului criptat sau mascat parțial în text clar; refuzată pentru securitate maximă.
- **Evidence:** Specificația Secrete & Raportare P29.
- **Source:** user · confidence high

## D-005 · Role-based access control: developer, profesor, admin
- **Status:** approved
- **Date:** 2026-11-26
- **Rule:** Aplicația implementează autentificare OAuth prin GitHub și trei roluri cu permisiuni distincte: `developer` (acces la propriile repo-uri, analize, comentarii PR, portofoliu public, badge-uri), `profesor` (acces la clase de studenți, metrici agregate, semnale de risc de performanță/calitate, export CSV/JSON) și `admin` (gestionare globală utilizatori, limite resurse containere, setări sistem).
- **Why:** Asigură delimitarea clară a responsabilităților și accesul securizat la datele educaționale și administrative.
- **Rejected:** Un singur tip de cont de utilizator cu permisiuni egale; refuzată din cauza cerințelor educaționale specifice.
- **Evidence:** Specificația rolurilor P29.
- **Source:** user · confidence high
