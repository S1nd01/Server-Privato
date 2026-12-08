# Download e notifiche di completamento

Il pannello mostra i trasferimenti non completati di qBittorrent, velocità, dimensione, percentuale, ETA e stato; l'anteprima compare in Servizi quando ci sono download non completati. La voce **Download** contiene anche i dieci torrent completati più di recente ancora presenti in qBittorrent.

## Attivazione (una sola volta)

Dalla radice del progetto, su Linux o WSL, senza sudo:

```bash
./src/scripts/sync-env.sh
docker compose up -d ntfy
python3 src/scripts/setup-download-monitor.py
docker compose up -d download-monitor
```

Inserisci il nome utente e la password che usi già nella Web UI di qBittorrent. Lo script crea un account ntfy dedicato, con permesso di sola scrittura sul primo argomento in `TELEGRAM_NTFY_TOPIC` (di serie `homeserver`), e salva il token insieme alle credenziali in `DATA_DIR/download-monitor/config/credentials.json`, con permessi privati. Non usare l'account ntfy amministratore o il token di sola lettura del ponte.

Se non hai ancora attivato il ponte, esegui `./src/scripts/telegram-setup.sh`. Non occorre un nuovo bot. Se modifichi l'argomento ntfy, riconfigura il monitor e il ponte e ricrea il container.

## Funzionamento

- Il processo legge la Web API autenticata di qBittorrent ogni 20 secondi. Non modifica torrent e non espone porte.
- Il pannello legge solo una fotografia locale delle informazioni necessarie; nessun accesso alla rete dei download da parte del backend. La pagina è riservata all'amministratore.
- Al primo rilevamento i download già conclusi non generano notifiche. Le conclusioni successive vengono registrate in SQLite e inviate a ntfy; in caso di errore rimangono in coda. La coda e lo storico degli eventi sopravvivono ai riavvii del container.
- Una notifica è consegnata a ntfy, non una conferma di consegna a Telegram. Il ponte esistente si occupa dell'inoltro; valgono i suoi limiti. Se il processo si interrompe esattamente dopo la pubblicazione ma prima del salvataggio, è possibile un duplicato.
- I nomi sono esclusi dalle notifiche salvo consenso durante il setup. Non vengono inviati hash, percorsi locali, credenziali, tracker o magnet link.
- Completato significa trasferimento completato in qBittorrent, non importazione avvenuta in Jellyfin. Un torrent completato e rimosso tra due rilevamenti potrebbe non essere osservato.
- Il monitor non va nella VPN: accede a qBittorrent tramite l'alias interno già usato da Radarr e Sonarr, anche con gluetun.

## Verifica e problemi

Controlla nella scheda Download lo stato del monitor e della pubblicazione ntfy. Avvia un piccolo download legittimo di prova, verifica che compaia nel pannello, chiudi il browser e verifica l'arrivo della notifica su ntfy e Telegram al termine. Se qBittorrent non è raggiungibile, controlla il suo stato e le credenziali. Il monitor attende 90 secondi tra errori di connessione/autenticazione per limitare i tentativi.

```bash
docker compose ps download-monitor
docker compose logs --tail=100 download-monitor
docker compose logs --tail=100 ntfy-telegram
```

Per aggiornare le credenziali rilancia lo script. Revoca eventuali token precedenti dall'utente dedicato ntfy. Non cancellare `download-monitor/state` se vuoi conservare la deduplicazione.
