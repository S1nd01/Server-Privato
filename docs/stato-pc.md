# Stato del PC (Linux)

La voce **Stato del PC** del pannello amministratore (/#/host) mostra CPU, carico, uptime, RAM, swap, alimentazione, batteria, sensori e spazio dei filesystem dati e foto. Si aggiorna ogni 5 secondi mentre la pagina è aperta e visibile; il primo campione CPU può non essere disponibile.

L'API GET /api/host/status richiede l'accesso amministratore e legge /proc e /sys/class in sola lettura. Non monta dispositivi, non richiede privilegi aggiuntivi, non esegue shell, non espone numeri di serie. Su Docker Desktop/WSL la telemetria può rappresentare la VM Linux, non il computer fisico. Se il kernel o il container non espongono un sensore, compare Non disponibile.

La salute della batteria è il rapporto tra capacità massima e nominale, usando energia o carica in unità coerenti. La carica istantanea è separata; l'autonomia è una stima, non una garanzia. Le soglie di ricarica sono solo lette, non modificate. I filesystem dati/foto non equivalgono necessariamente al disco di sistema.

Gli avvisi visivi (CPU >=85 °C, dati >=80%, batteria in scarica <=20%) sono indicativi e istantanei. Per lo storico usare Beszel; per SMART continuare anche a usare smart-check.sh e il backup indipendente. Nessun arresto, riavvio, cambio modalità o modifica delle soglie è abilitato da questa pagina. Prima di introdurre azioni automatiche occorre verificare il rilevamento della corrente sul portatile reale e la gestione dello stato desiderato dei servizi.

## Aggiornamento

Dalla directory del progetto, dopo aver verificato il branch e salvato le modifiche locali:

    docker compose up -d --build --no-deps backend frontend

Aprire la pagina Stato del PC da una sessione amministratore e confrontare batteria e temperature con upower -d e sensors. Gli altri container non devono essere ricreati. Su Linux nativo verificare anche la visibilità di /sys/class/power_supply e /sys/class/hwmon nel backend.

## Test

    python -m pytest -q src/backend/tests/test_host_status.py

La suite browser verifica la navigazione e la visualizzazione di dati di prova. Il test sul portatile reale rimane necessario.


## Monitor host facoltativo

Eseguire come utente del progetto (non root). Lo script legge DATA_DIR da .env; non esegue il contenuto del file, non usa Docker e non modifica i servizi. Crea `DATA_DIR/pc-monitor` con permessi 0700, separata da `panel` (database degli account). Il backend legge i report attraverso il mount esistente `/data/datadir:ro`. Non cambiare i permessi di panel. Se DATA_DIR non è scrivibile, creare solo la nuova directory con `sudo install -d -m 0700 -o "$(id -u)" -g "$(id -g)" /percorso/effettivo/data/pc-monitor` dopo aver verificato il percorso. I report precedenti in panel non vengono utilizzati; basta generare nuovi report. Ricostruire il backend dopo l'aggiornamento.

    python3 src/scripts/pc-monitor.py
    python3 src/scripts/pc-monitor.py --notify

Il secondo comando abilita le notifiche su ntfy locale (porta 2586, SMART_NTFY_TOPIC o homeserver, credenziali DIUN_NTFY_USER/DIUN_NTFY_PASSWORD). Gli avvisi vengono inviati dopo due rilevamenti consecutivi e al rientro, non ogni minuto. Il bridge Telegram esistente deve essere configurato per quel topic. Un errore di invio non viene registrato come invio riuscito. In caso di blackout anche router e connessione Internet potrebbero spegnersi: la consegna remota non è garantita.

Per la pianificazione permanente, usare crontab -e con il percorso assoluto reale del checkout:

    * * * * * /usr/bin/python3 /percorso/Server-Privato/src/scripts/pc-monitor.py --notify

La cron deve essere attiva; verificare systemctl is-active cron. I campioni scadono dopo 5 minuti. I sensori in tempo reale hanno precedenza sul report host quando disponibili. Rimuovere la riga per disattivare. Non avviare più pianificazioni in parallelo.

## SMART

    python3 src/scripts/pc-monitor.py --smart-device /dev/nvme0n1 --sudo-smart

Il flag --sudo-smart usa sudo -n smartctl solo se già autorizzato; altrimenti il report mostra errore di lettura. Non aggiungere regole sudo permissive per il pannello. Omettere il flag se smartctl ha già accesso al disco. Eseguire ogni giorno (per esempio con una seconda riga cron) solo dopo verifica manuale. I report SMART scadono dopo 48 ore. Non vengono memorizzati seriali o chiavi; i dati SMART non sostituiscono un backup. Il monitor non modifica UPower, BIOS o la politica di spegnimento critico.
