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
