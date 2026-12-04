# Stato del PC (Linux)

La voce **Stato del PC** del pannello amministratore (/#/host) mostra CPU, carico, uptime, RAM, swap, alimentazione, batteria, sensori e spazio dei filesystem dati e foto. Si aggiorna ogni 5 secondi mentre la pagina è aperta e visibile; il primo campione CPU può non essere disponibile.

L'API GET /api/host/status richiede l'accesso amministratore e legge /proc e /sys/class in sola lettura. Non monta dispositivi, non richiede privilegi aggiuntivi, non esegue shell, non espone numeri di serie. Su Docker Desktop/WSL la telemetria può rappresentare la VM Linux, non il computer fisico. Se il kernel o il container non espongono un sensore, compare Non disponibile.

La salute della batteria è il rapporto tra capacità massima e nominale, usando energia o carica in unità coerenti. La carica istantanea è separata; l'autonomia è una stima, non una garanzia. Le soglie di ricarica sono solo lette, non modificate. I filesystem dati/foto non equivalgono necessariamente al disco di sistema.

Gli avvisi visivi (CPU >=85 °C, dati >=80%, batteria in scarica <=20%) sono indicativi e istantanei. Per lo storico usare Beszel; per SMART continuare a usare smart-check.sh e il backup indipendente. Nessun arresto, riavvio, cambio modalità, invio automatico di notifiche o modifica delle soglie è abilitato da questa pagina. Prima di introdurre azioni automatiche occorre verificare il rilevamento della corrente sul portatile reale e la gestione dello stato desiderato dei servizi.

## Aggiornamento

Dalla directory del progetto, dopo aver verificato il branch e salvato le modifiche locali:

    docker compose up -d --build --no-deps backend frontend

Aprire la pagina Stato del PC da una sessione amministratore e confrontare batteria e temperature con upower -d e sensors. Gli altri container non devono essere ricreati. Su Linux nativo verificare anche la visibilità di /sys/class/power_supply e /sys/class/hwmon nel backend.

## Test

    python -m pytest -q src/backend/tests/test_host_status.py

La suite browser verifica la navigazione e la visualizzazione di dati di prova. Il test sul portatile reale rimane necessario.
