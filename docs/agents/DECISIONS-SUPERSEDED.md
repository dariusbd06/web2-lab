# Decisions superseded — web2-lab

<!-- graffino-agentic:begin v1 -->
> Decisions that no longer apply. **Never obeyed**; read only to explain old code or a
> past choice. Each points to the entry that replaced it. `ledger-lint.py --fix`
> keeps this file in sync: superseded entries move here from `DECISIONS.md`, and
> their index lines move here from its index.
<!-- graffino-agentic:end -->

## Index
- D-002 · Execution isolation: ephemeral Docker containers with strict resource limits and disabled network · _superseded-by D-012_
- D-007 · Professor risk signals: secret detected, zero tests, 48h commit concentration · _superseded-by D-011_
- D-008 · Tests execute inside the Ephemeral Container; counts feed metrics · _superseded-by D-013_
- D-011 · Professor risk signals: counted secret, zero tests, 48h commit concentration · _superseded-by D-014_

---

## D-002 · Execution isolation: ephemeral Docker containers with strict resource limits and disabled network
- **Status:** superseded-by D-012
- **Date:** 2026-11-26
- **Rule:** Niciun fișier descărcat din repository-ul analizat nu se execută direct pe serverul FastAPI sau în worker-ul RQ. Instrumentele externe (linters, test runners, unelte de audit) se execută exclusiv în containere Docker efemere gestionate prin Docker SDK for Python, cu `--network=none` în timpul execuției, limite stricte de CPU, RAM, limită de PID-uri, timeout configurabil și `--ignore-scripts` pentru instalarea pachetelor. Parsarea pur read-only, care nu execută cod din repository (regex + entropie pentru secrete în `secrets.py`, complexitate prin `ast.parse`, `git diff --shortstat`), poate rula pe gazda worker-ului.
- **Why:** Previne execuția de cod malițios, exfiltrarea de date sau atacurile de tip Denial of Service prin dependințe npm/pip compromise sau comenzi injectate în repository.
- **Rejected:** Rularea instrumentelor de analiză direct prin subprocese Python în worker; refuzată din motive critice de securitate și izolare.
- **Evidence:** Cerința Twist P29; docs/agents/ARCHITECTURE.md secțiunea Boundaries; Q-005 (clarificarea parsării read-only, 2026-12-01).
- **Source:** user · confidence high
- **Confirmed:** 2026-12-01

## D-007 · Professor risk signals: secret detected, zero tests, 48h commit concentration
- **Status:** superseded-by D-011
- **Date:** 2026-12-01
- **Rule:** Un repository dintr-o clasă primește un Semnal de Risc când: (a) ultimul Job de Analiză finalizat are cel puțin un secret detectat; (b) ultimul Job de Analiză finalizat are `tests.total == 0`; (c) repository-ul are cel puțin 3 commit-uri (CommitEvent) până la momentul de referință și peste 70% dintre ele sunt concentrate în cele 48 de ore dinaintea `ClassGroup.deadline`, sau dinaintea momentului curent când clasa nu are deadline. `ClassGroup.deadline` este un `DateTime` opțional.
- **Why:** Semnale simple, explicabile, pentru profesori.
- **Rejected:** Semnalele inițiale din ARCHITECTURE.md (scoruri în scădere, vulnerabilități ignorate, teste eșuate frecvent).
- **Evidence:** Q-007 (răspuns 2026-12-01); CONTEXT.md „Semnal de Risc”; minimul de 3 commit-uri cerut de utilizator (2026-12-01), ca un repository nou să nu fie semnalat fals.
- **Source:** user · confidence high
- **Confirmed:** 2026-12-01

## D-008 · Tests execute inside the Ephemeral Container; counts feed metrics
- **Status:** superseded-by D-013
- **Date:** 2026-12-01
- **Rule:** Când `repo.enabled_tests` este activ, worker-ul rulează testele în Containerul Efemer (`--network=none`): `pytest` pentru Python, `npm test --ignore-scripts` pentru JavaScript, `phpunit` pentru PHP. Numerele `passed`, `failed` și `total` sunt extrase din output și salvate în `metrics.tests`. Dacă nu există teste sau nu s-a executat niciunul, `total` este 0, ceea ce declanșează semnalul „zero tests” (D-007).
- **Why:** Metricile de teste și semnalul „zero tests” au nevoie de rezultate reale.
- **Rejected:** Detectarea fișierelor de test fără execuție.
- **Evidence:** Q-008 (răspuns 2026-12-01).
- **Source:** user · confidence high
- **Confirmed:** 2026-12-01

## D-011 · Professor risk signals: counted secret, zero tests, 48h commit concentration
- **Status:** superseded-by D-014
- **Date:** 2026-12-03
- **Rule:** Un repository dintr-o clasă primește un Semnal de Risc când: (a) ultimul Job de Analiză finalizat are cel puțin un secret numărat (D-010); (b) ultimul Job de Analiză finalizat are `tests.total == 0` și testele nu sunt în starea „could not run” (D-013); (c) repository-ul are cel puțin 3 commit-uri (CommitEvent) până la momentul de referință și peste 70% dintre ele sunt concentrate în cele 48 de ore dinaintea `ClassGroup.deadline`, sau dinaintea momentului curent când clasa nu are deadline. `ClassGroup.deadline` este un `DateTime` opțional.
- **Why:** Semnale simple și explicabile, fără alarme false din fixture-uri sau din teste care nu au putut rula.
- **Rejected:** Semnal „zero tests” și atunci când instalarea dependențelor eșuează.
- **Evidence:** Aprobarea utilizatorului (2026-12-03); `app/services/risk.py`.
- **Source:** user · confidence high
