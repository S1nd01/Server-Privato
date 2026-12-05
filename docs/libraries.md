# Foto API e Film e serie API

I due moduli riutilizzano Immich (server, database, cache e riconoscimento)
e Jellyfin/Seerr/Maintainerr. I nuovi bridge (64 MiB ciascuno, restart=no)
non hanno porte o accesso Docker, stanno ciascuno nella rete del proprio
motore. Il backend conserva le chiavi e usa due socket Unix dedicati.
Non si aggiungono immagini di servizi multimediali né si cambiano librerie
o database. Budget iniziali 3200 MiB Foto, 1664 MiB Film e serie, oltre alla
riserva del Core; non sono limiti cgroup per l'intero gruppo.

## Installazione

Aggiornare dal branch Core. Attendere la fine di upload, streaming, download
e backup, quindi scegliere Eco dal pannello prima di predisporre gruppi già
esistenti. Aggiornare Docker Gate (allowlist) e il pannello:

```bash
docker compose up -d --build backend frontend
python3 src/scripts/core-admin.py prepare photos --apply
python3 src/scripts/core-admin.py prepare media --apply
```

Entrambi i gruppi vengono predisposti senza avviarsi; non serve un up globale.
Non usare --force-recreate. Lo script non aggiorna i container esistenti; per
un eventuale aggiornamento delle immagini/database seguire le procedure
Immich/Jellyfin e fare un backup prima. Se un gruppo è in esecuzione lo script
rifiuta il provisioning. Verificare che le cartelle dati siano inizializzate.

## Foto

Attivare Foto e riconoscimento dal Core. Sul server aprire
http://127.0.0.1:2283 (oppure il corrispondente HTTPS Tailscale già configurato).
Creare l'account Immich se non esiste, poi nelle impostazioni account creare
una chiave limitata a **album.read** e **asset.statistics**.
`docker exec -it hs_backend python -m app.core.libraries photos`
verifica entrambi gli endpoint prima di salvare la chiave. La pagina Foto
mostra conteggi dell'account e fino a 20 album più recentemente aggiornati.
Non sono miniature o immagini effettive; aprire Immich per galleria, upload,
condivisione e ricerca. Nessun accesso al database o file originali dal bridge.
I backup del telefono e l'elaborazione ML richiedono il modulo attivo.
Il riconoscimento resta nello stesso gruppo e non è ancora una modalità separata.

## Film e serie

Dopo aver terminato le attività Foto, attivare Film e serie. Aprire
http://127.0.0.1:8096. Configurare librerie Jellyfin /media/Film e /media/Serie TV
se non sono già impostate. Creare una chiave dedicata da Dashboard -> API Keys.
È una chiave server, non necessariamente in sola lettura a livello Jellyfin:
la limitazione in sola lettura è applicata dal bridge.
`docker exec -it hs_backend python -m app.core.libraries media`.
La pagina Film e serie mostra conteggi MovieCount/SeriesCount/EpisodeCount
e fino a 20 film/serie aggiunti di recente. Riproduzione e account restano
in Jellyfin. Seerr si apre dalla pagina (porta 5055); non viene interrogato
dall'API v1. In esclusività Radarr e Sonarr sono spenti durante la visione:
Seerr/Maintainerr non possono contattarli e non esiste ancora un ponte
persistente per richieste/azioni automatiche. Usare richieste native
consapevolmente e non attivare regole automatiche di cancellazione.

## Contratti e limiti

GET /api/photos e GET /api/media, solo admin, sessione HomeServer esistente.
Nessuna mutazione; i relay hanno due endpoint fissi ciascuno:
Immich GET /api/assets/statistics, GET /api/albums;
Jellyfin GET /Items/Counts, GET /Items (query fissa, max 20).
I risultati sono proiezioni di campi selezionati, nessun token/percorso file.
Chiavi salvate in data/panel/{photos,media}-credentials.json (0600);
segreti in chiaro nella directory protetta, inclusi nel backup cifrato.
Non inviare chiavi in chat o Git. Nessuna chiamata applicativa se il modulo
non è interamente attivo. Cache RAM 30s, errori autenticazione 60s.
Il Core non legge automaticamente i file scaricati e non cambia l'utente
delle applicazioni native. Il contratto è testato con upstream HTTP sintetici;
la compatibilità effettiva con le versioni installate va verificata in locale.
