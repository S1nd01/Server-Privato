# Candidato migrazione Homarr e tre utility

**STAGING, non distribuire.** Questo ramo consolida il catalogo e la dismissione di RomM, non sostituisce ancora il frontend attivo. Il catalogo generato è un inventario amministrativo per il collaudo; non importarlo in registri globali Homarr accessibili a utenti standard.

## Perimetro

- Homarr come unica homepage (Streaming, Foto, Downloader, Utility, Security, Altro); Vaultwarden precede Pi-hole. Sia le tessere sia i controlli amministrativi autorizzati devono funzionare senza rinviare al precedente pannello.
- IT-Tools, Excalidraw, Vikunja, ciascuno isolato con limite di CPU/RAM, senza pubblicazione diretta o Docker socket. Per Vikunja conservare database e allegati; registrazione disabilitata una volta creati gli utenti autorizzati.
- RomM: rimuovere i servizi, le tessere e il proxy; conservare directory, database, libreria e archivi esistenti. Non usare `down -v`, `volume prune`, `--remove-orphans` o cancellazioni indiscriminate.
- n8n, Changedetection.io e Backrest non rientrano in questo rilascio; mantenere Restic. Home Assistant e CrowdSec non inclusi.

## Gate prima della distribuzione

1. Immagini amd64 fissate a digest o artefatti verificati SHA256 e scansionati senza HIGH/CRITICAL ed esclusioni. Accertare che l'immagine avviata coincida con quella collaudata.
2. CI verde per configurazione, unit test, browser e test di ripristino sintetico. Verificare anche la reale dashboard Homarr, l'isolamento tra utenti e le CRUD Vikunja.
3. Identità e autorizzazioni: un utente standard non deve ereditare la sessione privilegiata di un altro portale. Non usare token amministrativi condivisi, Docker socket o credenziali inoltrate al browser. Verificare grant per servizio su Tailscale, origine HTTPS e autenticazione nativa; nascondere le tessere non è un controllo di accesso. Non esporre pubblicamente tramite Funnel.
4. Verificare separatamente i grafici e lo stato servizi (Beszel e Uptime Kuma), con dati/credenziali minimi e viste private. I widget amministrativi non devono essere visibili a utenti standard.
5. Preflight locale in sola lettura: versione e configurazione effettive, servizi/healthcheck, spazio libero, memoria e swap, temperatura e contatori throttling, mappatura dei bind mount, container non appartenenti al progetto. Confrontare il checkout locale senza sovrascrivere cambiamenti non committati. Nessun pull massivo o build su host termicamente instabile.
6. Backup pre-migrazione: registrare snapshot esistenti; accertare che non vi siano job/retention pendenti. Usare l'opzione esplicita di conservazione degli snapshot solo dopo aver verificato la sua presenza nel backend effettivamente in esecuzione (oppure procedura equivalente verificata). Confermare verifica dati, ripristino controllato di un campione reale e spazio disponibile. Non ridurre la storia dei backup.
7. Approvazione esplicita della finestra di manutenzione e rollback identificato (immagini, configurazione, volumi, percorsi e route attuali) prima di intervenire sul server reale. Il candidato non autorizza automaticamente un deploy.

## Verifica e rollback

Avviare i nuovi servizi in isolamento e collaudare con un utente amministrativo e un utente standard, poi modificare solo le route necessarie, mantenendo DNS LAN, accesso remoto, foto, streaming e password manager. Se un controllo fallisce, ripristinare la route e il frontend precedenti e fermare solo i nuovi servizi, senza rimuoverne i dati. Verificare dopo il rollback salute API, DNS TCP/UDP e servizi preesistenti. I dati del vecchio pannello si mantengono finché il rollback è necessario, ma non devono essere utilizzati come una seconda homepage.

## Esito 18 dicembre 2026: rilascio bloccato

- [Tre utility, prova isolata completa](https://github.com/S1nd01/Server-Privato/actions/runs/50338386841), commit `fd7592db00b77aa883ae7b6b9206f7519b0c58f2`: hash di archivi e immagini, avvio, isolamento tra reti, login e CRUD Vikunja, persistenza dopo ricreazione, accessi anonimi negati, zero HIGH/CRITICAL alla data della prova. Gli artefatti statici scadono il 1 gennaio 2027; verificare nuovamente disponibilità, digest e risultati della scansione prima di una futura installazione. L'overlay di loopback non è una configurazione Tailscale live; non ne assumere il funzionamento remoto.
- [Homarr, rebuild pinned](https://github.com/S1nd01/Server-Privato/actions/runs/50338611729/job/155284923186): corretti i due finding npm, restano **52 HIGH Debian** senza correzioni indicate dal database dello scanner, zero CRITICAL. Nessuna deroga. Il risultato impedisce di promuovere l'immagine.
- [Homarr, prove Chromium](https://github.com/S1nd01/Server-Privato/actions/runs/50338849413): riuscite su immagine ufficiale e immagine aggiornata Debian, con categorie private e separazione amministratore/standard. Il rebuild finale non è stato avviato dopo il gate rosso. Il pilota `pilot/homarr-release-gate` (commit `eb89fd05397477239d8ba4524552e7a2d78e7fc4`) non contiene ancora il lancio diretto autorizzato di ciascun servizio. Non importare URL riservati nel registro App globale: gli utenti autenticati possono enumerarlo.
- Il candidato consolidato precedente (`5c01bdb`) ha superato [configurazione/regressioni/restore sintetico](https://github.com/S1nd01/Server-Privato/actions/runs/50339841675), [inventario](https://github.com/S1nd01/Server-Privato/actions/runs/50339841677) e [utility](https://github.com/S1nd01/Server-Privato/actions/runs/50339841725); ciò non costituisce un'autorizzazione al deploy. Le prove indipendenti non equivalgono a una migrazione reale. Mantenere invariati homepage, backend, dati e container in produzione fino a risoluzione dei blocchi e collaudo di accessi reali, grafici, backup e ripristino.

## Avvio non-root e rimozione Wget (18 dicembre, seconda prova)

Il [pilota isolato](https://github.com/S1nd01/Server-Privato/tree/41e0dd8e9965c92a410bdba9b8b61f32f13e0262) ha superato la prova funzionale [CI](https://github.com/S1nd01/Server-Privato/actions/runs/50368887069/job/155390207808) sul rebuild da sorgenti fissati: UID 10001, zero capability, no-new-privileges, filesystem root in sola lettura, montaggi controllati, state persistito. Il peer raggiunge solo nginx (HTTP e WebSocket); connessioni dirette a Next, WebSocket interno e Redis sono rifiutate. Primo avvio, browser admin/standard, board private, controlli FastAPI e conservazione della board dopo ricreazione superati con dati di prova.

Il gate Trivy grezzo della stessa immagine resta rosso: **50 HIGH, zero CRITICAL, 14 CVE Debian distinte**. Le anomalie Wget e npm non compaiono più. Il [report di applicabilità](https://github.com/S1nd01/Server-Privato/blob/bae8e19da586a178a9f773cc155007442d730429/docs/homarr-cve-applicability.md) spiega prerequisiti e confini della prova precedente. La mitigazione non è una patch Debian e non autorizza la deroga. Il pilot non è una release: rimangono il gate di sicurezza, launcher autorizzato reale, identità/ingressi e grafici, backup e ripristino reali, approvazione della distribuzione. Nessuna modifica alla produzione.

## Launcher, metriche e intersezione dei ruoli (18 dicembre, collaudo aggiuntivo)

- [Launcher isolato](https://github.com/S1nd01/Server-Privato/actions/runs/50390099286/job/155465490638): sessione nativa Homarr validata dal gateway, autorizzazione FastAPI, ticket monouso a breve durata fuori dalle URL, destinazione di prova autorizzata; negazione dell'accesso diretto, della ripetizione del ticket e degli account non corrispondenti.
- [Metriche isolate](https://github.com/S1nd01/Server-Privato/actions/runs/50389702123): widget privato CPU/RAM e stato dei servizi, senza nuovi demoni, socket o chiavi amministrative condivise. Aggiornamento manuale e campioni in memoria; il polling periodico dell'API stats produrrebbe ripetute richieste Docker. Per lo storico valutare Beszel con integrazione limitata in sola lettura.
- [Pilota combinato](https://github.com/S1nd01/Server-Privato/tree/406386866e9d096d0b35e0520177f9f0d80c0d60), [CI verde](https://github.com/S1nd01/Server-Privato/actions/runs/50390426558/job/155466639798): browser reale Homarr 2.16.0, due sessioni sintetiche, operazioni riservate (grafici, utenti, backup, riavvio) negate in entrambe le direzioni di divergenza dei ruoli; lista servizi filtrata, prova monouso vincolata all'operazione e negazione del replay. Azioni e destinazioni sono fixture, non servizi o dati reali.

Questi piloti funzionali restano separati dal candidato consolidato e non superano né modificano il gate Trivy. Per la produzione servono identità immutabili provisionate (oppure un IdP comune), registrazione non aperta, revoca verificata (le prove già emesse scadono ma non vengono oggi revocate istantaneamente), protezione effettiva di ogni ingresso, TLS/CORS verificato, assenza di accessi diretti non autorizzati, prova su workflow reali e rollback. Il collaudo di un campione di ripristino non equivale a un backup pre-migrazione aggiornato né al ripristino completo delle applicazioni. Non pubblicare dati o credenziali reali nei test.

## Specifica GUI: una sola homepage (desktop e mobile)

Layout obiettivo: stile scuro e denso, tessere compatte, colonne mobili dedicate, nessun link `Apri il Pannello`, nessun secondo frontend. L'utente deve poter aprire il servizio direttamente dall'area autorizzata. Se la visualizzazione desktop mette più widget in parallelo, su telefono usare colonne ridotte e navigazione senza scorrimento orizzontale.

1. Testata: stato generale, risorse CPU/RAM/disco/temperatura e uptime. Widget storici Beszel con credenziali strettamente limitate; status page Uptime Kuma curata per ruolo. Niente nuova scansione Docker periodica dal backend.
2. Aree Streaming, Foto, Downloader, Utility, Sicurezza e Altro. Sicurezza: Vaultwarden prima di Pi-hole. RomM esclusa dalle tessere, conservare i dati. Collegamenti solo da catalogo autorizzato per utente, non registro App globale con URL amministrativi.
3. Dove supportato nell'esatta versione: widget nativi Jellyfin (stream/media), Immich (statistiche), downloader, servizi *arr, DNS Hole. Non mostrare dati di streaming, foto, DNS o avanzamento download a utenti senza autorizzazione. Integrare solo con credenziali minimizzate.

### Matrice di parità con il frontend precedente

| Area da preservare | Equivalente nella GUI Homarr | API esistente / collaudo |
| --- | --- | --- |
| Home e servizi assegnati | Tessere dirette, stato, categorie, lista filtrata | GET /api/services, ruolo standard, negare deep link e accesso ad altri servizi |
| Servizi e dettagli | Stato, dettagli, risorse e container associati; avvio/stop/restart con conferme | GET /api/services/{sid}, POST /api/services/{sid}/{start,stop,restart}, azione container allowlisted |
| Risparmio / Normale | Selettore amministrativo con conferma e stato | GET /api/modes, POST /api/modes/{mid}/apply |
| Controlli | Comandi avvia/ferma/riavvia/log per nomi consentiti; filtri log tutti/errori/avvisi, output ultime 200 righe | Azioni per servizio/container e GET /api/services/{sid}/containers/{name}/logs; niente shell arbitraria |
| Riavvio host | Conferma esplicita e password admin come nel pannello | GET/POST /api/host/reboot; solo prova sintetica finché non autorizzato un riavvio reale |
| Backup | Stato, snapshot, log job, avvio backup/check/init quando appropriato. Conservazione esplicita copie precedenti | GET /api/backup/status, /snapshots, /jobs/current/logs; POST /api/backup/jobs; verificare flag preserve_existing, nessun pruning automatico inatteso |
| Utenti | Creazione utente standard, assegnazione servizi, rimozione/revoca e lista | GET/POST /api/users, DELETE /api/users/{username}; autorizzazione amministratore, conferma distruttiva |
| Rete | Stato Tailscale, dispositivi, sessione/installazione mobile | GET /api/tailscale/status, /api/session e logout; test PWA/HTTPS, vista privata |
| Accessi | Istruzioni di accesso/recupero senza mostrare password; comandi da copiare | GET /api/access; risposte private solo admin |
| Admin | Risorse host e consumi per servizio, ultimi sette giorni accessi | GET /api/stats (manuale/cached), /api/session/history, integrazione read-only Beszel; nessuna divulgazione a standard |

Le prove sintetiche precedenti coprono solo una parte delle operazioni: nessuna parità completa è dichiarata fino a test di tutti i casi, compresi errori e conferme. Homarr deve essere solo il frontend, con backend FastAPI e docker-gate invariati come perimetro di sicurezza; widget personalizzati o microviste integrate devono essere componenti funzionali della board, non embedding dell'intero pannello precedente. Prima sostituire la homepage, verificare reale identità, autorizzazioni al servizio, ingresso diretto negato, accesso admin, standard e anonimo, footer/scroll/layout su telefono, rollback e gate di scansione. Mantenere vecchio frontend disponibile soltanto per rollback offline finché il collaudo di produzione non è concluso.

## Sblocco scansione: runtime Alpine sperimentale (18 dicembre)

[Debian stable/security/backports](https://github.com/S1nd01/Server-Privato/actions/runs/50392199087/job/155472859884): nessun aggiornamento disponibile per i pacchetti interessati; collaudo funzionale verde, scansione grezza ancora **48 HIGH, 0 CRITICAL** (13 CVE; rispetto ai 50 precedenti non risultano patch installate, variazione del database scanner). Non eliminare pacchetti essenziali o metadati per forzare il gate.

Il [pilota Alpine da sorgenti fissati](https://github.com/S1nd01/Server-Privato/tree/dac67313) usa l'estrattore musl upstream con validazione delle dipendenze native, runtime Alpine 3.24.4 firmato, Node senza CLI npm di sviluppo e donor Redis aggiornato tramite pacchetti firmati. [CI 50395634966](https://github.com/S1nd01/Server-Privato/actions/runs/50395634966/job/155484763421) verde: restricted non-root/read-only, porte interne non raggiungibili dal peer, board private Chromium, persistenza dopo ricreazione, SBOM CycloneDX e scansioni **0 HIGH / 0 CRITICAL** dell'immagine esatta e donor Redis, senza esclusioni. Config image ID del runner `sha256:31c56ae5e7e2017de35ff0b364ffb192cc31a816743fa3f08f5b7c786de1ec0b`, non digest di registry; nessuna immagine pubblicata. È una costruzione sperimentale personalizzata basata sul processo musl ufficiale Homarr, non immagine OCI ufficiale supportata. Richiede artefatto immutabile/provenienza, aggiornamenti/manutenzione espliciti, nuova prova dei controlli combinati e identità su quel medesimo artefatto, validazione ingressi effettivi e rollback prima del deploy.

[GUI compatta](https://github.com/S1nd01/Server-Privato/tree/f454e1bb5efe401913604fa28ebbcb30e564c631), [CI 50396773786](https://github.com/S1nd01/Server-Privato/actions/runs/50396773786/job/155488682853): prototipo su Homarr reale con fixture sintetiche, 20 tessere e sei categorie, desktop 1440 e mobile 390 senza scorrimento orizzontale, metriche e controlli richiudibili, permessi ereditati dal pilota combinato. Restano da integrare tutte le operazioni del pannello e da collaudare il runtime Alpine con la GUI finale. Nessuna modifica alla produzione.
