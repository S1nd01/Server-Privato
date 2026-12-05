# Music Center — Navidrome

Modulo esclusivo music: Navidrome 0.65.0 (versione fissata, con aggiornamenti di
sicurezza), music-bridge. Limiti Docker 512 + 64 MiB, Navidrome 1,5 CPU e una
transcodifica concorrente. Budget di ammissione 640 MiB oltre alla riserva
generale. Nessun avvio all'avvio Docker; profilo music opzionale.
Navidrome esegue come PUID:PGID, legge DATA_DIR/music in sola lettura e conserva
database, cache e playlist in DATA_DIR/navidrome/data. Nessun catalogo Spotify,
scansione dei download incompleti o integrazione esterna. Metadati da tag locali.
No plugin, no condivisione pubblica, no Funnel.

## Avvio locale

1. Aggiorna il branch, poi dal terminale locale
   `docker compose up -d --build backend frontend` (Gate deve aggiornare l'allowlist).
2. `python3 src/scripts/core-admin.py prepare music` (anteprima);
   `python3 src/scripts/core-admin.py prepare music --apply` (creazione senza avvio).
   Lo script crea le due directory con l'utente PUID:PGID. Se i permessi non
   coincidono, correggere soltanto le directory interessate; non chown di tutta data.
3. Copia file audio che possiedi o sei autorizzato a usare nella directory
   music sotto DATA_DIR. Non spostare la libreria Jellyfin e non eseguire installer.
4. Verifica che il Core sia abilitato in modalità esclusiva. Termina i download
   e scegli Musica nella pagina Moduli. Apri http://127.0.0.1:4533 sul server.
   Crea subito l'account iniziale: non lasciare l'installazione senza admin.
5. Crea un account Navidrome normale e una chiave in Players & API keys (preferita);
   oppure usa username/password di quell'account.
   `docker exec -it hs_backend python -m app.core.music`.
   Il comando verifica ping prima di salvare in data/panel/music-credentials.json
   (0600, segreto conservato in chiaro nella directory protetta, backup cifrato).
6. La pagina Musica mostra fino a 30 album recenti via /api/music (solo admin).
   Riproduzione e playlist nella UI nativa. L'account HomeServer non è SSO.

## Accesso remoto opzionale

Solo dopo aver creato l'admin Navidrome e verificato accesso locale, aggiorna
Tailscale dal terminale fisico con `docker compose up -d --no-deps tailscale`.
Questo può interrompere l'accesso remoto per il tempo della ricreazione:
verificare la stessa identità tailnet e le ACL sulla porta HTTPS 4533.
Il servizio usa l'HTTPS Tailscale Serve e l'autenticazione propria Navidrome;
nessuna apertura della porta sul router. Non avviare Tailscale apposta se non
è configurato. La UI locale usa esclusivamente 127.0.0.1:4533.

## Event Bus e limiti

Il Core registra le transizioni music. Il destinatario music è già previsto
dall'Event Bus; in questa fase non consuma artifact.ready e non importa file
automaticamente: manca il registro artefatti verificati (Storage Manager).
Il bridge usa soltanto ping/getAlbumList2 via socket Unix. Nessuna chiave
nel browser, nessun accesso al socket Docker, nessun proxy HTTP generico.
La coda dei download e la riproduzione possono essere interrotte da una
commutazione manuale: prima terminarle; niente idle timeout automatico.
Restic salva navidrome/data eccetto cache, non i brani. Per coerenza fermare
Musica prima del backup.

La CI dedicata avvia Navidrome senza accesso Internet con un tono FLAC sintetico e credenziali effimere; il backend di prova non ha una rete TCP. Verifica lettura album via socket e persistenza dopo riavvio. L'opzione di sviluppo per l'admin iniziale è utilizzata esclusivamente nel test, non nel Compose reale.
