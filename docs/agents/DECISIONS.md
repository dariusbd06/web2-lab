# Decisions — web2-lab

<!-- graffino-agentic:begin v1 -->
> Constraints the code must obey. Status: `approved` (obey) · `proposed` (do not
> build on it) · `superseded-by <ID>` (kept to explain old code).
> Adding or changing an entry needs the user's OK (AGENTS.md → The gate).
<!-- graffino-agentic:end -->

## Index
- D-001 · Server stack: Python 3.12+, FastAPI, SQLAlchemy, PostgreSQL, Redis + RQ, Jinja2/HTMX (no Node.js on server)
- D-003 · Webhook processing: HMAC-SHA256 signature, idempotency, bounded concurrency, cancellation of obsolete jobs
- D-004 · Secrets detection: regex + Shannon entropy, partial hash storage (first 8 hex chars), never store plain secrets
- D-005 · Role-based access control: developer, profesor, admin
- D-006 · Commit activity stored per commit from push webhooks (CommitEvent)
- D-009 · Public portfolio visibility: per-user and per-repository flags, default on
- D-010 · Generic secret findings in test files are informational
- D-012 · Execution isolation: offline analysis containers and a prebuilt-only dependency install container
- D-013 · Tests run offline; "tests could not run" is distinct from "no tests"
- D-014 · Professor risk signals: counted secret, zero tests, 48h commit concentration, tests could not run
- D-015 · Lint uses Ruff's classic rule set
- D-016 · Teachers read their students' analysis reports, read-only

---

## D-001 · Server stack: Python 3.12+, FastAPI, SQLAlchemy, PostgreSQL, Redis + RQ, Jinja2/HTMX (no Node.js on server)
- **Status:** approved
- **Date:** 2026-11-26
- **Rule:** Serverul web și serviciile backend folosesc exclusiv Python 3.12+ (FastAPI, SQLAlchemy, Alembic, PostgreSQL, Redis + RQ, Jinja2, HTMX, Tailwind CDN, Chart.js CDN). Este interzisă rularea unui runtime Node.js direct pe serverul de producție/web.
- **Why:** Elimină dependențele externe complexe de Node pe serverul principal, reduce suprafața de atac și asigură mentenanță simplificată într-un singur ecosistem backend unificat.
- **Rejected:** Arhitectură SPA cu React/Vue/Node.js server; refuzată pentru a păstra stack-ul server-side curat, rapid și bazat pe HTMX.
- **Evidence:** Decizia utilizatorului din cerința P29; AGENTS.md secțiunea 2.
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

## D-006 · Commit activity stored per commit from push webhooks (CommitEvent)
- **Status:** approved
- **Date:** 2026-12-01
- **Rule:** La fiecare webhook `push` se salvează câte un rând `CommitEvent` (repository, SHA, timestamp commit) pentru fiecare intrare din `commits[]`, deduplicat pe (repository, SHA). Graficul săptămânal de activitate din portofoliu și semnalul de „cramming” se calculează exclusiv din aceste rânduri; activitatea se măsoară în commit-uri pe săptămână, niciodată în linii de cod.
- **Why:** Oferă timestamp-uri exacte fără apeluri suplimentare la GitHub API (C-005, rate limit).
- **Rejected:** Apeluri GitHub API pentru istoric; numărarea push-urilor analizate în loc de commit-uri.
- **Evidence:** Q-006 (răspuns 2026-12-01).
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

## D-010 · Generic secret findings in test files are informational
- **Status:** approved
- **Date:** 2026-12-03
- **Rule:** O constatare „Generic Secret Assignment” într-un fișier de test este în continuare detectată, stocată (doar hash parțial, D-004) și afișată, marcată „in test file”. Nu scade puncte și nu ridică Semnalul de Risc. Tipurile de token recunoscute (AWS, GitHub, Stripe, Slack, JWT, cheie privată) se numără integral peste tot, inclusiv în teste. Fișier de test: sub `tests/`, `test/` sau `__tests__/`, ori numit `test_*.py`, `*_test.py`, `*.test.js/ts`, `*.spec.js/ts` sau `*Test.php`.
- **Why:** Valorile false din fixture-uri aduceau scorul la 0.
- **Rejected:** Păstrarea scorării identice și curățarea fixture-urilor; o penalizare mai mică, plafonată, pentru fișierele de test. Risc acceptat: o parolă reală scrisă ca atribuire simplă într-un test nu costă puncte.
- **Evidence:** Propunerea aprobată de utilizator (2026-12-03); `app/analyzer/secrets.py`.
- **Source:** user · confidence high
- **Confirmed:** 2026-12-03

## D-012 · Execution isolation: offline analysis containers and a prebuilt-only dependency install container
- **Status:** approved
- **Date:** 2026-12-03
- **Rule:** Niciun fișier din repository-ul analizat nu se execută pe serverul FastAPI sau în worker-ul RQ. Instrumentele externe (linters, test runners, unelte de audit) rulează exclusiv în Containere Efemere gestionate prin Docker SDK, cu rețeaua dezactivată, limite de CPU, RAM și PID, timeout și fără capabilități. **Singura excepție de rețea** este containerul de instalare a dependențelor: nu montează codul din repository, ci doar un manifest reconstruit de worker numai din dependențe de registru (`requirements.txt`: nume și versiuni simple; `package.json`: versiuni de registru); instalează doar pachete prebuilt (`pip --only-binary=:all:`, `npm --ignore-scripts`, fără git) într-un director per job, montat apoi read-only în containerul de teste fără rețea. Manifestele care sunt linkuri simbolice sau conțin opțiuni, URL-uri sau căi sunt refuzate. Parsarea pur read-only care nu execută cod (secrete, `ast.parse`, `git diff --shortstat`, citirea manifestelor) poate rula pe gazda worker-ului.
- **Why:** Testele au nevoie de dependențe, fără ca vreun cod din repository să primească acces la rețea.
- **Rejected:** Rețea în containerul de teste; instalarea din sursă (sdist, scripturi de instalare); rularea instrumentelor pe gazdă.
- **Evidence:** Q-011 (răspuns 2026-12-03); `app/analyzer/deps.py`, `app/analyzer/sandbox.py`.
- **Source:** user · confidence high
- **Confirmed:** 2026-12-03

## D-013 · Tests run offline; "tests could not run" is distinct from "no tests"
- **Status:** approved
- **Date:** 2026-12-03
- **Rule:** Când `repo.enabled_tests` este activ, worker-ul instalează dependențele declarate (D-012), apoi rulează testele în Containerul Efemer fără rețea: `pytest`, `npm test --ignore-scripts` sau `phpunit`. Numerele sunt salvate în `metrics.tests`, iar starea în `metrics.test_status`: `ok`, `none` (nu există teste), `could_not_run` (instalare eșuată sau refuzată, colectare eșuată, rulare neterminată; motivul în `metrics.test_error`) sau `disabled`. „could not run” nu scade puncte și nu ridică semnalul „zero tests”.
- **Why:** Un proiect ale cărui teste nu pornesc nu este un proiect fără teste.
- **Rejected:** Raportarea ca zero teste.
- **Evidence:** Q-011 (răspuns 2026-12-03); `app/worker/tasks.py`, `app/analyzer/checks.py::classify_test_run`.
- **Source:** user · confidence high
- **Confirmed:** 2026-12-03

## D-014 · Professor risk signals: counted secret, zero tests, 48h commit concentration, tests could not run
- **Status:** approved
- **Date:** 2026-12-03
- **Rule:** Un repository dintr-o clasă primește un Semnal de Risc când: (a) ultimul Job de Analiză finalizat are cel puțin un secret numărat (D-010); (b) ultimul Job de Analiză finalizat are `tests.total == 0` și testele nu sunt în starea „could not run” (D-013); (c) repository-ul are cel puțin 3 commit-uri (CommitEvent) până la momentul de referință și peste 70% dintre ele sunt concentrate în cele 48 de ore dinaintea `ClassGroup.deadline`, sau dinaintea momentului curent când clasa nu are deadline; (d) ultimul Job de Analiză finalizat are `test_status == "could_not_run"`, inclusiv când doar o parte din limbaje nu au rulat. `ClassGroup.deadline` este un `DateTime` opțional. Semnalul (d) nu schimbă scorul.
- **Why:** Un `requirements.txt` stricat nu trebuie să treacă neobservat cu scor 100.
- **Rejected:** Fără semnal pentru teste care nu au putut rula (D-011).
- **Evidence:** Cererea utilizatorului (2026-12-03); `app/services/risk.py`.
- **Source:** user · confidence high
- **Confirmed:** 2026-12-03

## D-015 · Lint uses Ruff's classic rule set
- **Status:** approved
- **Date:** 2026-12-03
- **Rule:** Lint-ul rulează `ruff check --no-cache --isolated --select E4,E7,E9,F` în Containerul Efemer. Configurația Ruff din repository este ignorată. O rulare care nu se termină corect este „lint could not run”, nu zero probleme.
- **Why:** Setul implicit al Ruff 0.17 este în mare parte de stil și aplica penalizarea maximă de 25 de puncte aproape oricărui proiect.
- **Rejected:** Setul implicit al versiunii de Ruff din imagine; configurația proprie a repository-ului.
- **Evidence:** Cererea utilizatorului (2026-12-03); `app/analyzer/checks.py::RUFF_COMMAND`.
- **Source:** user · confidence high
- **Confirmed:** 2026-12-03

## D-016 · Teachers read their students' analysis reports, read-only
- **Status:** approved
- **Date:** 2026-12-03
- **Rule:** Un profesor poate citi istoricul și constatările repository-urilor conectate ale studenților din clasele pe care le predă. Nu poate comuta setări, reporni analize sau deconecta acele repository-uri. Adminul citește orice raport (și își păstrează drepturile din D-005). Celelalte conturi primesc 403.
- **Why:** Profesorul trebuie să poată verifica ce a declanșat un Semnal de Risc.
- **Rejected:** Acces la orice repository pentru orice profesor; drepturi de modificare pentru profesor.
- **Evidence:** Cererea utilizatorului (2026-12-03); `app/web/dashboard.py::viewable_repo`.
- **Source:** user · confidence high

