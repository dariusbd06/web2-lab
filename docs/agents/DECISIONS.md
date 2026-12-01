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
- D-006 · Commit activity stored per commit from push webhooks (CommitEvent)
- D-007 · Professor risk signals: secret detected, zero tests, 48h commit concentration
- D-008 · Tests execute inside the Ephemeral Container; counts feed metrics
- D-009 · Public portfolio visibility: per-user and per-repository flags, default on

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
- **Rule:** Niciun fișier descărcat din repository-ul analizat nu se execută direct pe serverul FastAPI sau în worker-ul RQ. Instrumentele externe (linters, test runners, unelte de audit) se execută exclusiv în containere Docker efemere gestionate prin Docker SDK for Python, cu `--network=none` în timpul execuției, limite stricte de CPU, RAM, limită de PID-uri, timeout configurabil și `--ignore-scripts` pentru instalarea pachetelor. Parsarea pur read-only, care nu execută cod din repository (regex + entropie pentru secrete în `secrets.py`, complexitate prin `ast.parse`, `git diff --shortstat`), poate rula pe gazda worker-ului.
- **Why:** Previne execuția de cod malițios, exfiltrarea de date sau atacurile de tip Denial of Service prin dependințe npm/pip compromise sau comenzi injectate în repository.
- **Rejected:** Rularea instrumentelor de analiză direct prin subprocese Python în worker; refuzată din motive critice de securitate și izolare.
- **Evidence:** Cerința Twist P29; docs/agents/ARCHITECTURE.md secțiunea Boundaries; Q-005 (clarificarea parsării read-only, 2026-12-01).
- **Source:** user · confidence high
- **Confirmed:** 2026-12-01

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

## D-006 · Commit activity stored per commit from push webhooks (CommitEvent)
- **Status:** approved
- **Date:** 2026-12-01
- **Rule:** La fiecare webhook `push` se salvează câte un rând `CommitEvent` (repository, SHA, timestamp commit) pentru fiecare intrare din `commits[]`, deduplicat pe (repository, SHA). Graficul săptămânal de activitate din portofoliu și semnalul de „cramming” se calculează exclusiv din aceste rânduri; activitatea se măsoară în commit-uri pe săptămână, niciodată în linii de cod.
- **Why:** Oferă timestamp-uri exacte fără apeluri suplimentare la GitHub API (C-005, rate limit).
- **Rejected:** Apeluri GitHub API pentru istoric; numărarea push-urilor analizate în loc de commit-uri.
- **Evidence:** Q-006 (răspuns 2026-12-01).
- **Source:** user · confidence high
- **Confirmed:** 2026-12-01

## D-007 · Professor risk signals: secret detected, zero tests, 48h commit concentration
- **Status:** approved
- **Date:** 2026-12-01
- **Rule:** Un repository dintr-o clasă primește un Semnal de Risc când: (a) ultimul Job de Analiză finalizat are cel puțin un secret detectat; (b) ultimul Job de Analiză finalizat are `tests.total == 0`; (c) repository-ul are cel puțin 3 commit-uri (CommitEvent) până la momentul de referință și peste 70% dintre ele sunt concentrate în cele 48 de ore dinaintea `ClassGroup.deadline`, sau dinaintea momentului curent când clasa nu are deadline. `ClassGroup.deadline` este un `DateTime` opțional.
- **Why:** Semnale simple, explicabile, pentru profesori.
- **Rejected:** Semnalele inițiale din ARCHITECTURE.md (scoruri în scădere, vulnerabilități ignorate, teste eșuate frecvent).
- **Evidence:** Q-007 (răspuns 2026-12-01); CONTEXT.md „Semnal de Risc”; minimul de 3 commit-uri cerut de utilizator (2026-12-01), ca un repository nou să nu fie semnalat fals.
- **Source:** user · confidence high
- **Confirmed:** 2026-12-01

## D-008 · Tests execute inside the Ephemeral Container; counts feed metrics
- **Status:** approved
- **Date:** 2026-12-01
- **Rule:** Când `repo.enabled_tests` este activ, worker-ul rulează testele în Containerul Efemer (`--network=none`): `pytest` pentru Python, `npm test --ignore-scripts` pentru JavaScript, `phpunit` pentru PHP. Numerele `passed`, `failed` și `total` sunt extrase din output și salvate în `metrics.tests`. Dacă nu există teste sau nu s-a executat niciunul, `total` este 0, ceea ce declanșează semnalul „zero tests” (D-007).
- **Why:** Metricile de teste și semnalul „zero tests” au nevoie de rezultate reale.
- **Rejected:** Detectarea fișierelor de test fără execuție.
- **Evidence:** Q-008 (răspuns 2026-12-01).
- **Source:** user · confidence high
- **Confirmed:** 2026-12-01

## D-009 · Public portfolio visibility: per-user and per-repository flags, default on
- **Status:** approved
- **Date:** 2026-12-01
- **Rule:** `User.portfolio_public` (implicit `True`) controlează pagina `/u/{username}`, care returnează 404 când este dezactivată. `Repository.is_public_portfolio` (implicit `True`) controlează dacă un repository conectat apare pe portofoliu. Ambele se comută din `/dashboard`.
- **Why:** Developerul decide ce este public.
- **Rejected:** Portofoliu privat implicit.
- **Evidence:** Q-009 (răspuns 2026-12-01).
- **Source:** user · confidence high
- **Confirmed:** 2026-12-01

