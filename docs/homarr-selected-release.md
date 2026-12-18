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
- Il ramo consolidato non ha ancora un esito CI integrato verificato. Le prove indipendenti non equivalgono a una migrazione reale. Mantenere invariati homepage, backend, dati e container in produzione fino a risoluzione dei blocchi e collaudo di accessi reali, grafici, backup e ripristino.

## Avvio non-root e rimozione Wget (18 dicembre, seconda prova)

Il [pilota isolato](https://github.com/S1nd01/Server-Privato/tree/41e0dd8e9965c92a410bdba9b8b61f32f13e0262) ha superato la prova funzionale [CI](https://github.com/S1nd01/Server-Privato/actions/runs/50368887069/job/155390207808) sul rebuild da sorgenti fissati: UID 10001, zero capability, no-new-privileges, filesystem root in sola lettura, montaggi controllati, state persistito. Il peer raggiunge solo nginx (HTTP e WebSocket); connessioni dirette a Next, WebSocket interno e Redis sono rifiutate. Primo avvio, browser admin/standard, board private, controlli FastAPI e conservazione della board dopo ricreazione superati con dati di prova.

Il gate Trivy grezzo della stessa immagine resta rosso: **50 HIGH, zero CRITICAL, 14 CVE Debian distinte**. Le anomalie Wget e npm non compaiono più. Il [report di applicabilità](https://github.com/S1nd01/Server-Privato/blob/bae8e19da586a178a9f773cc155007442d730429/docs/homarr-cve-applicability.md) spiega prerequisiti e confini della prova precedente. La mitigazione non è una patch Debian e non autorizza la deroga. Il pilot non è una release: rimangono il gate di sicurezza, launcher autorizzato reale, identità/ingressi e grafici, backup e ripristino reali, approvazione della distribuzione. Nessuna modifica alla produzione.
