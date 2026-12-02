# CONTEXT — web2-lab vocabulary

<!-- graffino-agentic:begin v1 -->
> The approved terms for this project. Use each term exactly as defined, in the part
> of speech given. Never swap in a synonym; never use a word on an _Avoid_ line.
<!-- graffino-agentic:end -->

**Developer** (noun) — utilizatorul care deține un repository, autor al commit-urilor și beneficiar al feedback-ului automat și al portofoliului.
_Avoid_: programator, coder, autor

**Profesor** (noun) — utilizatorul cu rol didactic care administrează clase de studenți, vizualizează metrici agregate, analizează semnale de risc și exportă rapoarte.
_Avoid_: instructor, mentor, teacher

**Admin** (noun) — utilizatorul cu privilegii globale de configurare a sistemului, alocare de resurse și management al utilizatorilor.
_Avoid_: superuser, root, moderator

**Analiză** (noun) — procesul complet de inspectare a unui commit sau PR, alcătuit din linting, teste, calcul de complexitate ciclomatică, audit de securitate și căutare de secrete.
_Avoid_: scanare, inspecție, verificare, build

**Container Efemer** (noun) — instanță temporară de container Docker, creată special pentru o singură analiză, configurată fără acces la rețea și distrusă imediat după finalizare.
_Avoid_: sandbox persistent, mediu virtual, container gazdă

**Job de Analiză** (noun) — unitatea asincronă de lucru din coada Redis RQ ce conține metadatele despre commit, statusul execuției și legătura către containerul activ.
_Avoid_: task, proces, fir de execuție

**Entropie Shannon** (noun) — metrica matematică utilizată pentru măsurarea gradului de aleatorie al unui șir de caractere pentru detectarea cheilor și parolelor generate automat.
_Avoid_: complexitate șir, randomness

**Badge SVG** (noun) — imagine vectorială în format SVG generată dinamic și cache-uită, care reflectă scorul de calitate al unui proiect.
_Avoid_: iconiță, sticker, etichetă

**Semnal de Risc** (noun) — indicator calculat automat pentru profesori pe un repository al unui student: (a) secret numărat în ultima analiză (D-010), (b) zero teste (`tests.total == 0`, fără starea „could not run”), (c) activitate concentrată: minimum 3 commit-uri, dintre care peste 70% în cele 48h dinaintea deadline-ului clasei (sau a momentului curent); sau (d) testele nu au putut rula („could not run”). Vezi D-014.
_Avoid_: alertă student, notificare de pericol, avertisment
