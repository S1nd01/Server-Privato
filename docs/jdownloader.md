# Download HTTP — JDownloader 2

Motore gratuito per contenuti autorizzati. Nella pagina Download ci sono
due viste: qBittorrent e JDownloader. Il Core attiva **un solo modulo**
alla volta: Download HTTP ferma l'intero gruppo torrent/Arr, riducendo
il carico sul Dell. Lo stato del container è nel pannello; coda e progressi
reali sono nella GUI nativa raggiungibile da HTTPS Tailscale (porta 5800).
Nessun servizio MyJDownloader necessario. Nessun API remoto o legacy abilitato
dal Core. Il login JDownloader è separato dal login del pannello.

## Installazione
Da un terminale **locale**, in Eco e senza backup attivi:
```bash
sudo apt install apache2-utils
python3 src/scripts/core-admin.py prepare download_http --apply
docker compose up -d --build --force-recreate docker-gate backend frontend
docker compose up -d --no-deps --force-recreate tailscale
```
Il prepare crea solo i due percorsi dedicati e, alla prima esecuzione,
chiede una password per admin con htpasswd bcrypt; non modifica
password esistenti. Non avvia container. Il Gate riceve solo il nome
aggiuntivo in allowlist, nessun nuovo endpoint Docker. La ricreazione
Tailscale è necessaria per la nuova rete jd e serve.json: interrompe
momentaneamente le connessioni remote. Non eseguirla da una sessione
che dipende esclusivamente da Tailscale. Non usare down -v o up globale.
Verifica le ACL/grants della tailnet: porta 5800 solo amministratori;
non configurare Funnel. Nessuna porta host. Il proxy termina HTTPS
Tailscale e usa TLS con certificato locale non verificato verso il
container, come Portainer. La rete jd è condivisa solo con Tailscale.

## Primo avvio
Attiva Download HTTP dalla pagina Moduli. Resta attivo il controllo
termico a 85 °C (o soglia già configurata), riserva disco e RAM.
Java ha heap 384 MiB, container 1 GiB e 1 CPU. L'init dell'immagine usa
root per preparare l'ambiente; l'applicazione gira con USER_ID/GROUP_ID.
Root filesystem read-only, tmpfs, no socket Docker, nessun privilegio
aggiunto, nessuna porta VNC pubblicata, terminale/file manager web spenti.
Apri la vista JDownloader 2 in Download, poi Apri stato download.

Prima di inserire URL:
- Settings > General: cartella /output, 1 download simultaneo, verifica
  avvio automatico disattivato.
- Settings > Archive Extractor: disabilita l'estensione e l'estrazione
  dopo download; non attivare Event Scripter o API legacy.
- Lascia MyJDownloader scollegato se non serve.
Questi settaggi sono manuali, non bloccati a livello Docker. Non eseguire
pacchetti sul server. Controlla la capacità: il Resource Manager effettua
una verifica prima dell'avvio, non impone una quota sugli scaricamenti.
La configurazione e la coda persistono; niente estrazione o import
automatici da parte del Core. Ferma e verifica la coda prima di cambiare
modulo. Gli aggiornamenti interni di JDownloader restano possibili.

## Storage
I file stanno in data/media/downloads/jdownloader (esclusi da Restic).
Storage mostra Download HTTP. In Eco, per un file autorizzato completato:
```bash
python3 src/scripts/storage-import.py games --source http "cartella/demo.zip"
sudo python3 src/scripts/storage-import.py games --source http "cartella/demo.zip" --authorized --confirm-completed --apply
```
Se il lock richiede sudo anche per anteprima, usa sudo sullo stesso
comando; la copia abbandona root. Il comando copia un file, non cartelle,
verifica SHA-256 e conserva l'originale. Dopo, attiva Scambio file.
Le configurazioni cfg e webauth-htpasswd entrano nel backup Restic in Eco.

## VPN
Tailscale protegge la GUI, non l'uscita Internet dei download. Non modifica
la configurazione Gluetun/qBittorrent. Se CORE_REQUIRE_DOWNLOAD_VPN=1,
il Core rifiuta l'avvio HTTP anziché aggirare la policy. Un exit node
richiederebbe un altro dispositivo e una configurazione di routing
specifica per i container; non configurato. Non è un servizio di anonimato.

## Collaudo
Usa un piccolo file di prova autorizzato, verifica progresso nella GUI
e poi l'integrità della copia. Test automatici: configurazione, Core
esclusivo, rifiuto policy VPN, storage, build. Il primo avvio reale e
l'accesso TLS attraverso la tailnet vanno verificati sul server.

La CI include anche un avvio reale con immagine fissata, verifica del processo Java, endpoint TLS e presenza dell'account di test; non autentica un browser nella tailnet e non prova un download reale.

## File Hosting Manager

La terza scheda di Download Center analizza localmente nel browser fino a 50 URL (uno per riga), distingue magnet v1, indirizzi con possibile file diretto e pagine web, indica il dominio, elimina duplicati esatti e segnala errori di formato. La compatibilità del plugin e la disponibilità reale non sono deducibili dall’URL; verificarle nella UI nativa di JDownloader. Il pannello non visita URL, non risolve redirect, non invia link al backend, non archivia le liste, non scarica o avvia moduli. Per contenuti autorizzati è possibile copiare gli indirizzi HTTP(S) validi dopo conferma esplicita, quindi usare LinkGrabber in JDownloader. La diagnostica è una guida manuale, non legge i log del motore. Nessun nuovo endpoint, porta, credenziale, relay o privilegio. Il digest OCI multiarchitettura nella configurazione predefinita consente al runtime di selezionare la variante nativa; eventuali override esistenti in .env restano invariati.

## File Hosting Manager V2 — report facoltativo del motore

La GUI nativa rimane il metodo predefinito. Il report è una fotografia in sola lettura
di LinkGrabber e della coda, non un controllo remoto, non uno stato in tempo reale.
Si usa solo se si sceglie esplicitamente di collegare JDownloader al servizio esterno
MyJDownloader (account richiesto). Non attivare API legacy, Event Scripter, Funnel,
UPnP o forwarding. Il ruolo admin HomeServer non conferisce accesso a MyJDownloader.
Nessun cambio alle reti, alle porte, ai container o al backend. Non è necessario
usare questo servizio per continuare a scaricare dalla GUI nativa.

1. Per contenuti autorizzati, configurare facoltativamente l'account MyJDownloader
   nell'app nativa e annotare il nome esatto del dispositivo.
2. Sul PC Linux, come utente normale, creare un ambiente Python separato dalla
   repo e installare il client Python di terze parti (non ufficiale):
   ```bash
   python3 -m venv ~/.venvs/homeserver-jd-report
   ~/.venvs/homeserver-jd-report/bin/python -m pip install myjdapi==1.1.11
   ~/.venvs/homeserver-jd-report/bin/python src/scripts/jd-report.py --device "NOME_DISPOSITIVO" --allow-myjd
   ```
   L'email e la password sono richieste dal terminale senza eco. Non inserirle
   nel .env, nella shell history, nel report o nel pannello. Il client comunica
   con il servizio MyJDownloader; la sessione viene chiusa al termine. Non usa
   l'API legacy. Il comando richiede un nome dispositivo univoco. Non lo eseguire
   come root. Non è uno scheduler: eseguirlo a richiesta.
3. Copiare solo il JSON risultante nella nuova scheda Report JDownloader.
   L'importazione avviene nel browser, senza persistenza o invio al backend.
   Non pubblicare il report: contiene nomi di file e domini privati.
4. Si visualizzano fino a 50 voci per lista, disponibilità riportata dal motore,
   byte scaricati/totali, velocità e raggruppamenti multipart indicativi basati
   sui nomi nella stessa coda e sullo stesso hosting. Una parte mancante fra
   quelle osservate non dimostra l'incompletezza dell'archivio; il report può
   essere troncato. L'assenza di voci non dimostra incompatibilità di un plugin.
   Il report non fa partire controlli di disponibilità, non carica URL e non
   aggiunge, avvia, cancella o modifica alcun download. Non aggira restrizioni.
   Stato e compatibilità di un link specifico restano da verificare in LinkGrabber.
   Non confronta automaticamente il report con i link incollati in V1.

Test automatici con un client sintetico e dati fittizi, nessun accesso MyJDownloader
in CI. Il primo collegamento reale richiede account e autorizzazione del proprietario.
Documentazione API: https://my.jdownloader.org/developers/

## File Hosting Manager V3 — collegamento facoltativo

Alternativa al report manuale V2. Si usa il servizio autenticato MyJDownloader
tramite client Python di terze parti myjdapi 1.1.11, dal backend sulla rete panel
già esistente (nessuna nuova rete, porta, mount o privilegio). Non attivare l'API
legacy. L'integrazione rimane disabilitata fino alla configurazione locale.
Usare un account dedicato al solo JDownloader del HomeServer: l'account esterno
ha capacità più ampie di quelle esposte dal pannello.

1. Nella GUI nativa, collegare facoltativamente MyJDownloader, annotare il nome
   esatto del dispositivo, disabilitare avvio automatico, auto-estrazione,
   Event Scripter e regole Packagizer che possano avviare o spostare file.
2. Aggiornare solo backend e frontend con `docker compose up -d --build --no-deps backend frontend`.
   Non ricreare JDownloader o Tailscale. Nessun prepare se il modulo esiste.
3. Con Download HTTP attivo: `docker exec -it hs_backend python -m app.core.jd_live`.
   Confermare esplicitamente il servizio esterno, inserire credenziali, nome
   dispositivo e domini HTTPS esatti autorizzati (es. releases.ubuntu.com).
   La configurazione verifica un dispositivo univoco e ne fissa l'ID.
   Il file data/panel/jd-live-credentials.json (0600) contiene credenziali in
   chiaro sul filesystem protetto, incluso nel backup cifrato del pannello.
   Non inviare il file in chat o Git. Per disabilitare: scollegare l'account
   dalla GUI MyJDownloader, revocare le sessioni esterne e rimuovere soltanto
   il file con `docker exec hs_backend rm -f /data/panel/jd-live-credentials.json`.
   Le sessioni vengono aperte per richiesta e chiuse al termine; un errore
   di chiusura non equivale a revoca garantita.
4. In Download > File Hosting Manager incollare URL HTTPS di contenuti
   autorizzati, confermare i diritti e inviare a LinkGrabber. Il motore
   analizza in modo asincrono; il job ID conferma ricezione, non disponibilità.
   Il pannello non richiede avvio, estrazione o deep decrypt. Avvio dei file
   selezionati e autenticazioni restano nella GUI nativa. Le automazioni native
   non sono controllate dal Core e devono essere disattivate come sopra.
5. Il monitor aggiorna ogni 30 s quando la pagina è visibile, letture limitate
   a 50 elementi per lista, cache 20 s, si ferma in caso di errore. Mostra
   l'intera coda del dispositivo dedicato, non solo i link inviati dal pannello.

API admin (autenticazione e protezione scritture esistenti):
GET /api/jd/configuration, GET /api/jd/status, POST /api/jd/links.
Lock Core, modulo esclusivo attivo, nessuna VPN obbligatoria; prima dell'invio
controlla backup e riserva disco. Massimo 10 URL HTTPS per richiesta, domini
esatti, niente credenziali in URL, IP letterali o porte non standard.
La lista domini è una restrizione sugli URL iniziali, non un firewall:
redirect, DNS e plugin dipendono da JDownloader; non autorizzare fonti non
fidate. Non si aggiungono crawler, aggiramento di protezioni o accessi
automatici a siti. Non esiste un controllo continuo del disco, non è un
sistema di anonimato e il Core non avvia il download dalla V3.
Il servizio esterno vede i dati necessari all'analisi e gestione dei link.
CI: test con motore sintetico; nessuna credenziale reale. Collaudare con un
piccolo file pubblico autorizzato (ad esempio SHA256SUMS del sito Ubuntu).
