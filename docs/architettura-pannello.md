# Struttura del pannello

## Backend

- `app/main.py`: composizione FastAPI, lifespan, gestore errori, health,
  statistiche e operazioni Docker. Le operazioni Docker rimangono qui fino
  all'integrazione della PR di stabilizzazione.
- `app/session_routes.py`: sessioni, login/logout, utenti standard e storico.
- `app/host_routes.py`: stato e richiesta facoltativa di riavvio dell'host.
- `app/auth.py`: autorizzazione, protezione delle richieste browser, limite
  tentativi e verifica password condivisa tra login e riavvio.
- `app/backup.py`, `app/access.py`, `app/tailscale.py`: router già separati.

I nuovi router vengono inclusi in FastAPI con la dipendenza globale
`require_access`. Non montare le route in una seconda applicazione senza
la stessa autorizzazione. Metodi HTTP, URL, codici di risposta, cookie,
formati JSON e catalogo dei servizi restano invariati. Nessuna migrazione
SQLite o modifica dei volumi è richiesta.

## Frontend

- `src/App.jsx`: routing, sessione corrente, navigazione e composizione delle pagine.
- `src/hooks/useDashboardData.js`: stato remoto, refresh, polling dei servizi
  ogni 5 secondi, statistiche ogni 15 secondi e cache snapshot.
- `src/hooks/useDashboardActions.js`: comandi di servizio, modalità, backup
  e stati di attesa.
- `src/hooks/useInstallPrompt.js`: registrazione service worker e installazione PWA.

L'API client resta in `src/api.js`. I componenti pagina continuano a ricevere
gli stessi dati e callback. Il refactoring non modifica il contratto di polling
o la politica di gestione degli errori; eventuali miglioramenti della
concorrenza lato browser e cancellazione delle richieste sono interventi
separati.

## Test

```bash
python -m pip install -r src/backend/requirements.txt pytest httpx
python -m pytest -q src/backend/tests src/docker-gate src/telegram
npm ci --prefix src/frontend
npm run build --prefix src/frontend
python -m pip install playwright==1.58.0
python -m playwright install --with-deps chromium
python -m pytest -q src/frontend/tests
```

I nuovi test verificano il contratto OpenAPI, l'autenticazione globale dei
router estratti e la scadenza della sessione dal pannello. Il workflow
condivide la correzione runner Ubuntu 24.04 della PR di stabilizzazione.
Le PR sono indipendenti; in fase di merge conservare sia i nuovi router
sia la gestione dipendenze/lock delle operazioni Docker.
