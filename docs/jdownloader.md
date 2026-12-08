# JDownloader 2 (download HTTP/HTTPS autorizzati)

Servizio opzionale gestibile dal pannello; non si avvia con un normale `docker compose up`. Rete jd dedicata, nessuna porta pubblicata sull'host, GUI HTTPS via Tailscale sulla porta 5800. Limitare la porta 5800 agli amministratori nelle ACL/grants della tailnet; niente Funnel. TLS verso il container usa il certificato locale non verificato, come Portainer. Tailscale non instrada i download in una VPN: l'uscita Internet resta diretta. Non usare questa configurazione se la propria policy impone una VPN per i download.

## Migrazione

Da un terminale locale, con download e backup fermi. Se il container esiste già, verificare prima progetto e mount con:

```bash
docker inspect jdownloader --format '{{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.project.working_dir"}}'
docker inspect jdownloader --format '{{range .Mounts}}{{println .Source "->" .Destination}}{{end}}'
```

I mount attesi sono DATA_DIR/jdownloader/config -> /config e DATA_DIR/media/downloads/jdownloader -> /output. Conservare i dati e l'account esistente; non eliminare container o volumi per risolvere un 403. Se il progetto o i percorsi sono diversi, fermarsi e riconciliare il deploy prima della ricreazione. Creare le directory con sync-env.sh come utente abituale, non root.

Per una nuova installazione, verificare il percorso DATA_DIR nel .env, installare apache2-utils e creare un file webauth-htpasswd con htpasswd -B -c e account admin dentro jdownloader/config, solo se non esiste già. Directory config 0700, file 0600, proprietario PUID/PGID. Non sovrascrivere credenziali esistenti o seguire symlink. Non avviare senza autenticazione configurata.

```bash
docker compose --profile jdownloader config --quiet
python3 src/scripts/check-config.py
docker compose up -d --force-recreate --no-deps docker-gate
docker compose up -d --build --no-deps backend
docker compose up -d --force-recreate --no-deps tailscale
docker compose --profile jdownloader up --no-start --no-deps jdownloader
```

Ricreare Tailscale solo da terminale locale: interrompe temporaneamente l'accesso remoto. Avviare JDownloader dal pannello e verificare GUI HTTPS e autenticazione. Il download e la configurazione sono persistenti, ma questa integrazione non aggiunge una nuova sorgente al backup Restic; conservare una copia separata e protetta della configurazione. Il servizio non integra il Core a moduli esclusivi o MyJDownloader degli altri branch.
