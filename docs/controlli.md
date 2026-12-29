# Controlli

Apri **Controlli** nel pannello dopo l’accesso. Seleziona un container per caricare fino a 200 righe recenti. I filtri **Errori** e **Avvisi** cercano parole come `error` e `warning` nelle righe caricate. I log possono contenere dati sensibili.

La riga di comando accetta queste operazioni:

- `avvia jellyfin`
- `ferma radarr, sonarr`
- `riavvia jellyfin`
- `log jellyfin errori`
- `log jellyfin avvisi`
- `riavvia server`, dopo aver abilitato il servizio host

Usa i nomi indicati dal selettore. Un comando su più container restituisce un esito per ciascuno. I container protetti dall’arresto, come Tailscale, conservano tale vincolo.

## Operazioni su gruppi di servizi

Gli interruttori della sezione Servizi rispettano il catalogo `DEPENDENCIES` in `src/backend/app/services.py`. L'avvio attende i provider con healthcheck richiesto da Compose, l'arresto procede nell'ordine inverso e il riavvio di un gruppo con più container esegue un arresto seguito da un avvio. Il pannello verifica prima che tutti i container obbligatori esistano. Non accende implicitamente servizi estranei al gruppo.

Il controllo di un singolo container resta intenzionalmente diretto: prima di riavviare un database o il provider VPN mentre altri container lo usano, preferisci il riavvio del gruppo. Gli errori parziali non comportano rollback automatici; controlla i log e aggiorna lo stato prima di ripetere l'operazione. Un timeout del browser o del proxy non garantisce che l'operazione sia stata annullata.

## Riavvio facoltativo su Linux con systemd

Abilitalo solo se chi ha l’account admin può anche riavviare il computer. Il backend scrive una richiesta vuota nel volume del pannello. Systemd sul computer osserva quel file ed esegue una sola operazione fissa. Il percorso deve essere quello effettivamente montato da Compose come `/data/panel`. Usa un percorso assoluto semplice, senza spazi o caratteri speciali, negli esempi di seguito.

Come amministratore del computer, crea `/etc/systemd/system/homeserver-reboot.path`:

```ini
[Unit]
Description=Osserva la richiesta di riavvio del pannello

[Path]
PathExists=/percorso/assoluto/data/panel/reboot.request
Unit=homeserver-reboot.service

[Install]
WantedBy=multi-user.target
```

Crea `/etc/systemd/system/homeserver-reboot.service`:

```ini
[Unit]
Description=Riavvia Linux su richiesta del pannello
ConditionPathExists=/percorso/assoluto/data/panel/reboot.request

[Service]
Type=oneshot
ExecStartPre=/usr/bin/rm -- /percorso/assoluto/data/panel/reboot.request
ExecStart=/usr/bin/systemctl --no-block reboot
```

Prima di attivare l’unità, controlla che il percorso corrisponda a `DATA_DIR/panel` e che il file `reboot.request` sia assente. Un file già presente attiverebbe il riavvio all’avvio dell’unità. Poi esegui `sudo systemctl daemon-reload` e `sudo systemctl enable --now homeserver-reboot.path`. Imposta `PANEL_HOST_REBOOT=1` in `.env` e ricrea il backend con `docker compose up -d --build backend`.

Dalla GUI, conferma inserendo la password admin. **Richiesta registrata** indica che il backend ha scritto il file. Puoi consultare l’esito sul computer con `journalctl -u homeserver-reboot.service`.

Per disattivare la funzione, disabilita l’unità con `sudo systemctl disable --now homeserver-reboot.path`, rimuovi un eventuale file di richiesta rimasto e ripristina `PANEL_HOST_REBOOT=0` prima di ricreare il backend.
