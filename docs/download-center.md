# Download Center — prima API applicativa del Core

HomeServer Core resta il punto d'accesso amministrativo. Il modulo download già
presente include ora download-bridge, un relay Python con destinazione fissa
qbittorrent:8080, raggiungibile soltanto tramite socket Unix applicativo nel
volume Docker download_bridge_socket. Il backend monta il volume in sola
lettura; nessuna nuova porta, nessun accesso al socket Docker, nessun cambio
delle reti del backend o del tunnel Gluetun. Il relay è root senza capability,
rootfs sola lettura, limitato a 64 MiB. Il suo socket è 0600. Il gruppo Download
automatici include ancora qBittorrent e le sue integrazioni esistenti: non
introduce un secondo motore né consente l'avvio separato di qBittorrent.

## Prima configurazione (Linux)

1. Terminare le attività in corso. Aggiornare il branch e costruire backend,
   frontend e Docker Gate con `docker compose up -d --build backend frontend`.
   Gate deve essere ricreato da Compose perché cambia la sua allowlist.
2. Predisporre il gruppo fermo: `python3 src/scripts/core-admin.py prepare download`
   e, dopo aver verificato il piano, aggiungere `--apply`. Se già attivo, usare
   Eco prima di predisporlo. Verificare che .env e cartelle dati siano corretti.
3. Per usare l'orchestratore, configurare CORE_EXCLUSIVE_ENABLED=1 nel .env
   (solo dopo aver controllato gli altri servizi), ricreare backend/frontend,
   scegliere Download automatici in Moduli. Il Resource Manager può rifiutare
   l'avvio per RAM, disco o temperatura: non aggirare il controllo.
4. Aprire qBittorrent dalla WebUI locale http://127.0.0.1:8080 e usare la propria
   password WebUI, non quella di HomeServer. Creare la categoria **hs-personal**
   con percorso assoluto **/media/downloads/hs-personal**. Non assegnare questa
   categoria a Radarr/Sonarr. Configurare il salvataggio dei file incompleti
   senza spostarli fuori dalla directory personale, verificare i limiti di
   coda e banda del motore. Se la WebUI rifiuta il relay, verificare i domini
   host consentiti e aggiungere qbittorrent se necessario: non disabilitare
   la verifica Host o CSRF e non attivare il bypass di autenticazione.
5. Eseguire `docker exec -it hs_backend python -m app.core.downloads`.
   Le credenziali sono richieste interattivamente, salvate in
   data/panel/download-credentials.json (0600) e non mostrate al browser.
   Sono in chiaro sul filesystem protetto, incluse nel backup Restic del panel:
   custodire l'archivio cifrato. Non inviarle in chat né inserirle in Git.
6. Aprire Download nel pannello. Inserire un magnet autorizzato (v1 BTIH),
   confermare i diritti di download e condivisione, aggiungerlo in pausa,
   poi avviare. Usare un contenuto libero per il collaudo.

## Contratto API (admin)

GET /api/downloads — categoria personale, avanzamento, velocità e coda (max 100).
POST /api/downloads — magnet e authorized=true; conserva solo l'infohash,
esclude tracker, webseed e URL forniti dall'utente, evita duplicati.
POST /api/downloads/{hash}/start|stop|remove|record — controlla categoria e
save_path prima di ogni azione. remove rimuove il torrent senza cancellare i
file; record registra download.completed nell'Event Bus solo se il motore
lo segnala completato. Non è un evento artifact.ready: lo Storage Manager
dovrà registrare e verificare gli artefatti reali prima di consegnarli.

Il motore mantiene la coda e i dati in data/qbittorrent e data/media.
La protezione disco controlla lo spazio prima di add/start e usa il margine
del Resource Manager. Non è una quota né un controllo continuo: i magnet
senza metadati non hanno ancora una dimensione nota. Nessun download diretto,
scraping, ricerca automatica, import musicale o esecuzione dei file in v1.
Per i magnet DHT-only può non essere possibile trovare peer. Il filtro del
pannello non è un isolamento di filesystem da Radarr/Sonarr, che condividono
già /media; non modificare la categoria da client esterni durante una richiesta.
Le azioni sono serializzate nel Core e coordinate con le commutazioni, ma
la WebUI esterna non partecipa al lock. Nessun arresto automatico per inattività.

Il relay convalida anche il corpo form: aggiunta limitata al magnet canonico, categoria e percorso fissi; start/stop a un singolo hash; rimozione solo deleteFiles=false. La workflow download-center usa un motore qBittorrent effettivo in rete interna e un backend senza rete, con credenziali effimere e un hash sintetico.
