# User discovery: ipoteze și ghid de interviu

> **Stare: interviul nu a fost încă realizat.** Documentul conține ipoteze ale echipei, scrise
> după ce funcționalitățile au fost deja proiectate, și întrebările cu care le vom verifica. Nu
> citează nicio persoană.

## Utilizatorul vizat (ipoteză)

Un cadru didactic care coordonează laboratoare de programare și evaluează într-un semestru
zeci de repository-uri GitHub.

## Ipoteze de verificat

| # | Presupunem că | Funcționalitatea care depinde de ipoteză | Ar fi infirmată dacă |
|---|---|---|---|
| I1 | Colectarea și actualizarea manuală a temelor consumă mult timp | Autentificare GitHub, webhook la push și pull request | temele sunt deja colectate automat și fără efort |
| I2 | Rularea codului studenților pe calculatorul propriu este riscantă și incomodă | Teste și linter în containere izolate, fără rețea | codul nu este rulat la evaluare sau există deja o soluție sigură |
| I3 | Parolele și token-urile ajung în repository-uri și sunt observate târziu | Detecția secretelor | profesorul nu întâlnește problema sau nu o consideră a sa |
| I4 | Lucrul concentrat înainte de termen spune ceva util | Semnalul pentru activitate în ultimele 48 de ore | semnalul nu ar schimba nicio decizie sau ar fi perceput ca nedrept |
| I5 | Este greu de văzut la nivel de clasă cine are nevoie de ajutor | Panoul de clase, semnale de risc, export | o foaie de calcul acoperă deja nevoia |
| I6 | Studenții vor o dovadă publică și verificabilă a muncii lor | Portofoliu public și badge-uri | studenții nu vor ca rezultatele să fie publice |

## Ghid de interviu (30 de minute)

Întrebările cer exemple din experiență și nu prezintă soluția înainte de final.

1. Povestiți-mi cum ați evaluat ultimul set de teme, de la primire până la notă.
2. Ce parte v-a luat cel mai mult timp? Cam cât?
3. Rulați codul studenților? Unde și cum? S-a întâmplat ceva neplăcut?
4. Când v-ați dat seama ultima dată, prea târziu, că un student are dificultăți?
5. Ați găsit vreodată parole sau chei într-o temă? Ce ați făcut?
6. Ce informații despre felul în care a lucrat un student influențează evaluarea?
7. Ce ați încercat deja (unelte, scripturi, platforme) și de ce ați renunțat sau ați păstrat?
8. Ce date despre studenți nu ar trebui să fie vizibile altora?
9. La final, după o scurtă demonstrație: ce ați folosi în semestrul următor și ce ar lipsi?

## Notițe (de completat după interviu)

- Data și durata:
- Rolul persoanei și acordul ei pentru consemnare:
- Răspunsuri, cu exemplele date:
- Pentru fiecare ipoteză I1–I6: confirmată, infirmată sau neclară, și de ce:
- Pain points și nevoi apărute:
- Cerințe funcționale și non-funcționale noi sau schimbate:
- Ce modificăm în produs:
