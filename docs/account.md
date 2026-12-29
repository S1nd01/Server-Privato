# Account del pannello

Dopo aver aggiornato il repository, esegui dalla directory del progetto:

```bash
docker compose up -d --build docker-gate backend frontend
docker compose exec backend python -m app.accounts
```

Il secondo comando chiede due volte la password senza mostrarla. Crea l’account `admin`; eseguilo di nuovo per recuperare la password. Il recupero chiude tutte le sessioni precedenti dell’admin. Apri il pannello HTTPS via Tailscale, oppure `http://localhost:8088` sul server, e accedi usando `admin` e la nuova password.

Il vecchio token API è accettato solo fino alla creazione dell’admin, per permettere l’aggiornamento da versioni precedenti. Dopo aver verificato il login, lascia vuoti `API_TOKEN_HASH` e `API_TOKEN` nel tuo `.env` e aggiorna il container con `docker compose up -d backend`. La GUI usa soltanto username e password.

## Permessi

- **Admin:** accede a tutte le funzioni del pannello, ai log e alle azioni sui container. Il riavvio opzionale del server richiede di reinserire la password.
- **Standard:** in **Utenti**, l’admin crea un account e assegna intere categorie oppure singoli servizi. La selezione di una categoria equivale alla selezione di tutti i servizi assegnabili al suo interno; è possibile togliere singoli servizi. Il portale mostra soltanto le categorie e i servizi assegnati. Le API amministrative rispondono `403`. La rimozione dell’account revoca anche le sue sessioni.
- **Protezione degli accessi web:** Tailscale Serve inoltra le porte HTTP a Caddy. Per i servizi protetti, Caddy interroga `/api/proxy-auth/{servizio}` del backend prima di inoltrare la richiesta. L’endpoint verifica la sessione e il grant nel database; senza sessione risponde `401`, senza permesso `403`. Per le richieste che includono `Origin`, verifica anche che hostname e porta coincidano con il servizio richiesto, così una pagina aperta su un’altra porta non può riutilizzare la sessione del portale.
- **Servizi con client nativi:** Immich, Jellyfin, Vaultwarden, Plex, qBittorrent, ntfy e Copyparty mantengono l’autenticazione nativa per non interrompere app mobili, client API o WebDAV. Per questi servizi il grant del portale non è un secondo controllo di accesso: configura utenti, token e permessi direttamente nell’applicazione. Anche la porta TCP 22000 di Syncthing resta un flusso diretto tramite Tailscale.
- **Limite operativo:** le porte pubblicate su loopback restano raggiungibili dal sistema host; Jellyfin e Seerr possono inoltre essere esposti in LAN tramite `LAN_BIND_ADDR`. L’autorizzazione del portale si applica al percorso Tailscale → Caddy, non sostituisce le credenziali native né il firewall del server.

Per limitare anche quello che un utente può fare **dentro** Jellyfin, Immich o gli altri servizi, configura lì il suo account e i permessi di sola lettura. I collegamenti del pannello raggiungono applicazioni con accessi separati. Applica le regole di accesso Tailscale se vuoi limitare anche l’accesso diretto alle rispettive porte.

## Password e sessioni

Lo username è univoco, senza distinzione tra maiuscole e minuscole. La password deve avere da 15 a 128 caratteri e superare i controlli sui valori deboli. Per aggiungere una lista locale di password compromesse, salva in `$DATA_DIR/panel/password-blocklist.sha256` un digest SHA-256 esadecimale per riga. Il controllo avviene localmente.

Gli account e gli hash Argon2id sono salvati in `$DATA_DIR/panel/accounts.sqlite3`; proteggi questo file e la sua copia di backup. Le sessioni scadono dopo 12 ore, terminano al logout e usano cookie `HttpOnly`, `Secure` e `SameSite=Strict`. Il cookie ha percorso `/` perché Caddy deve poterlo verificare anche sulle porte dei servizi. Caddy redige il valore del cookie prima di inoltrare la richiesta all’applicazione, così il token del portale non viene consegnato ai servizi upstream. Usa l’indirizzo HTTPS di Tailscale quando accedi da un altro dispositivo.
