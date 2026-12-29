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
- **Limite di rete da completare:** questa assegnazione protegge il portale e le sue API, ma non sostituisce le ACL Tailscale. Finché i servizi sono pubblicati direttamente dal nodo Tailscale condiviso, un dispositivo autorizzato a raggiungere quel nodo potrebbe tentare l'accesso diretto alle porte. Non considerare l'assegnazione nel portale una barriera di rete; la separazione per identità/categoria richiede ACL Tailscale e un'identità di rete per ciascun perimetro.

Per limitare anche quello che un utente può fare **dentro** Jellyfin, Immich o gli altri servizi, configura lì il suo account e i permessi di sola lettura. I collegamenti del pannello raggiungono applicazioni con accessi separati. Applica le regole di accesso Tailscale se vuoi limitare anche l’accesso diretto alle rispettive porte.

## Password e sessioni

Lo username è univoco, senza distinzione tra maiuscole e minuscole. La password deve avere da 15 a 128 caratteri e superare i controlli sui valori deboli. Per aggiungere una lista locale di password compromesse, salva in `$DATA_DIR/panel/password-blocklist.sha256` un digest SHA-256 esadecimale per riga. Il controllo avviene localmente.

Gli account e gli hash Argon2id sono salvati in `$DATA_DIR/panel/accounts.sqlite3`; proteggi questo file e la sua copia di backup. Le sessioni scadono dopo 12 ore, terminano al logout e usano cookie protetti. Usa l’indirizzo HTTPS di Tailscale quando accedi da un altro dispositivo.
