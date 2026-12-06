# Backup con Restic

Salva Vaultwarden, le foto di Immich, la configurazione di Pi-hole, Jellyfin e dei servizi di download in un archivio **cifrato** (AES-256 con autenticazione) e deduplicato: ogni copia aggiunge solo ciò che è cambiato.

**Il backup parte solo quando l'amministratore lo avvia dal pannello** (sezione Backup). Non c'è nessun orario automatico. L'archivio sta su un **disco esterno** che colleghi al server solo quando serve.

## HomeServer Core e Storage Manager

In modalità esclusiva il backup dei dati richiede **Eco**: termina i
download, i caricamenti e le riproduzioni prima di commutare. Non si
arrestano automaticamente i servizi infrastrutturali. Il lock del
pannello coordina avvio Restic, transizioni, import, lista snapshot,
migrazione disco, verifica del ripristino e copia fuori sede. Qualunque
job Restic in stato non inattivo blocca queste operazioni. Non usare
Portainer o comandi Docker manuali durante un backup.

I job Restic nuovi sono senza rete. Il vecchio `restic_job` creato prima
del Gate o per un altro archivio viene mostrato come legacy senza
ispezione per ID. Se compare questo avviso, verifica che sia fermo,
conserva il log se necessario e usa:

```bash
docker inspect -f '{{.State.Status}}' restic_job
python3 src/scripts/core-admin.py retire-restic-job
python3 src/scripts/core-admin.py retire-restic-job --apply
```

Si rimuove soltanto il vecchio container inattivo, non l'archivio,
gli snapshot o i volumi. La CLI rifiuta i job attivi e quelli validi
dell'archivio corrente. Non usare `docker rm -f` o `-v`.

Il pannello mostra la riserva disponibile dell'archivio
(`BACKUP_RESERVE_GIB=2` di default). Se condivide il filesystem dati
si applica anche la riserva Core. Il controllo è preventivo, non una quota:
un backup molto grande può comunque esaurire lo spazio. Un archivio locale
sullo stesso filesystem non protegge dal guasto dell'SSD. Il percorso e il
marcatore di un disco rimovibile devono essere su un mount effettivo e
distinto dal filesystem dati; non scollegare il disco durante il lavoro.

La data dell'ultimo backup completo è associata al percorso dell'archivio.
I vecchi stati senza associazione non vengono attribuiti automaticamente
al nuovo archivio. Verifica gli snapshot e ripristina una copia.

## Perché manuale e su disco esterno

- Un disco collegato solo durante il backup non subisce una scarica sul server, un ransomware o un errore di cancellazione. Un disco lasciato **sempre collegato** protegge dal guasto dell'SSD, ma non da questi tre rischi.
- Il disco, anche se sta accanto al portatile, **non è una copia fuori casa**: un furto o un incendio colpiscono entrambi. Per quello serve una seconda destinazione (vedi Limiti).
- Un backup che dipende da te può essere dimenticato: il pannello mostra un avviso quando l'ultima copia ha più di `BACKUP_WARN_DAYS` giorni (14 di default, `0` = mai).

## Attivazione

La passphrase la crea l'installazione (`start.sh`, `sync-env.sh` o `setup-windows.bat`) la prima volta: viene salvata in `~/.restic-pass` (permessi 600) e te la mostra **una volta sola**.
**Copia la passphrase fuori dal server** (non nel Vaultwarden di questo stesso server): senza, i backup non si aprono più.

Poi collega il disco, montalo e lancia, col tuo utente e senza `sudo`:

```bash
./src/scripts/backup-disco.sh                       # elenca i dischi montati e chiede quale usare
./src/scripts/backup-disco.sh /media/utente/BACKUP  # oppure indica tu il percorso
./src/scripts/backup-disco.sh --stato               # configurazione attuale
./src/scripts/backup-disco.sh --locale              # torna all'archivio in data/backups/restic
```

Lo script controlla che sia un disco diverso da quello dei dati e che si possa scrivere, crea sul disco la cartella `homeserver-restic` e il file marcatore `.homeserver-backup`, scrive `RESTIC_REPO_DIR`, `BACKUP_DISK_DIR` e `BACKUP_MOUNT_PARENT` nel `.env` e riavvia il backend e il filtro Docker con i nuovi percorsi. Se esiste già un archivio locale, ti chiede se copiarlo sul disco (non lo cancella). Per un disco nuovo usa ext4: `sudo chown $USER: /media/utente/BACKUP` se non è scrivibile.

Nel pannello, sezione Backup: **Prepara l'archivio** (una volta sola) e **Esegui backup**. A lavoro finito: espelli il disco dal sistema e scollegalo.

## Cosa succede se il disco non è collegato

Il disco si riconosce dal file `.homeserver-backup`, che esiste solo sul disco. Senza, il pannello rifiuta ogni operazione ("Il disco di backup non è collegato"). Il controllo serve perché Docker, davanti a un percorso inesistente, **lo crea sul disco di sistema**: senza il marcatore, un backup a disco scollegato riempirebbe l'SSD del server credendo di scrivere sul disco esterno. Anche Docker rifiuta il montaggio se la directory dell’archivio manca, sia dal pannello sia dal servizio `restic` usato da terminale.

Il backend vede il disco anche se lo colleghi dopo l'avvio perché monta la cartella madre (`BACKUP_MOUNT_PARENT`, per esempio `/media/utente`) in sola lettura con propagazione `rslave`. Serve che la radice dell'host sia condivisa. Se `docker compose up` risponde *not a shared or slave mount*:

```bash
sudo mount --make-rshared /
```

(Su Ubuntu con systemd di solito è già così; il comando vale fino al riavvio.)

## Chi può fare il backup

Solo l'amministratore. Le rotte che scrivono (`POST /api/backup/jobs`: prepara, backup, controlla) dichiarano `require_admin` e `check-config.py` controlla che non ne compaia una senza. Anche la consultazione dei backup è riservata all’admin.

## Pulizia delle copie vecchie

Dopo un backup manuale senza errori o avvisi, il backend esegue `restic check --read-data`, verifica che lo snapshot appena creato sia il più recente e comprenda tutte le origini delle copie precedenti, poi esegue `forget --keep-last 1 --prune` per host e tag homeserver. `RESTIC_KEEP_LAST` nel .env permette di aumentare la retention (minimo 1). Se cambi librerie o mancano origini, la pulizia viene saltata per non perdere dati. Se il backup o la verifica falliscono, restano le copie precedenti. Attendi la conclusione della pulizia prima di scollegare il disco; non serve tenere aperto il browser. Un solo snapshot non protegge da cancellazioni accidentali già presenti nelle origini. Il controllo Restic non sostituisce una prova di ripristino.

## Cosa viene salvato

Questi percorsi sono relativi a `DATA_DIR`:

- `vaultwarden`, `immich/upload` (foto e dump automatici del database), `pihole`, `jellyfin/config`.
- `seerr/config`, `radarr/config`, `sonarr/config`, `prowlarr/config`, `qbittorrent/config`, `recyclarr/config`, `maintainerr`, `bazarr/config`.
- `kuma`, `ntfy`, `beszel/data`, `unmanic/config`, `panel`, `tailscale` (identità e indirizzo del server nella tailnet).
- `syncthing`, `romm/assets`, `romm/config`, `copyparty/cfg`.
- `jdownloader/config/cfg`, `jdownloader/config/webauth-htpasswd` (coda, configurazione, account web; non i download o il programma).

La libreria foto esterna viene inclusa quando è disponibile. Film, serie, download, ROM, Portainer e Diun sono esclusi.
Miniature, video convertiti, registri e locandine di Radarr/Sonarr sono esclusi (si rigenerano).
Prima del backup Vaultwarden viene copiato in modo coerente; se non riesce, il backup parte comunque. Il pannello conserva l’avviso dell’ultimo tentativo di backup e segnala anche quando non trova alcun dump di Immich.

**Verifica una volta** in Immich (Amministrazione, Impostazioni, *Backup del database*) che i dump automatici siano attivi: il database non viene copiato mentre è in uso.

Il backup notturno di Vaultwarden (GnuPG, ultime 14 copie, cron alle 03:00 se l'hai attivato) è un'altra cosa: resta **automatico**, locale in `data/backups/vaultwarden`, oppure nel percorso indicato in `BACKUP_DIR`.

Per Vaultwarden, `BACKUP_DIR` nel `.env` indica dove scrivere gli archivi. Se cambi questo percorso e hai una pianificazione cron, esegui `HS_VW_CRON=1 ./src/scripts/sync-env.sh --percorsi` per aggiornare anche il percorso del log. Per un archivio Restic su disco rimovibile usa `backup-disco.sh`, che configura il controllo del disco.

La directory `navidrome/data` contiene database, account e playlist musicali (cache esclusa). La libreria `music` non è inclusa per default. Per un backup coerente di Navidrome fermare il modulo prima del backup.

Le seguenti opzioni, tutte a 0 per default, si possono attivare nel .env
solo dopo aver verificato la capacità dell'archivio:

- `RESTIC_INCLUDE_MUSIC=1`: include `music`.
- `RESTIC_INCLUDE_MEDIA=1`: include `media/Film` e `media/Serie TV` (non i download).
- `RESTIC_INCLUDE_FILES=1`: include `scambio` e `sync`.

Applica con `docker compose up -d --build backend frontend`. I download
personali non sono inclusi automaticamente. I database dei servizi
infrastrutturali e del pannello possono essere ancora in uso: Eco riduce
il rischio ma non dimostra la consistenza applicativa. Immich richiede
dump recenti (avviso oltre 48 ore); verifica la capacità di ripristinare il DB.

La retention raggruppa gli snapshot per host e insieme dei percorsi.

## Ripristino

Per provare il ripristino con il disco collegato:

```bash
./src/scripts/verifica-ripristino.sh           # ultimo snapshot
./src/scripts/verifica-ripristino.sh ID        # snapshot specifico
```

Lo script usa `restic restore --verify`, crea una cartella nuova sotto `$DATA_DIR/restore` e registra data e ID nel pannello solo a verifica riuscita. Serve spazio per i file ripristinati. La verifica controlla i file ripristinati. Per validare le applicazioni, usa un ambiente isolato: apri un allegato di prova in Vaultwarden e carica un dump di Immich per confrontare accesso e foto. Per Vaultwarden usa anche la [procedura dedicata](vaultwarden.md).

Per elencare gli snapshot e ripristinare manualmente:

```bash
docker compose --profile tools run --rm restic -r /repo snapshots
docker compose --profile tools run --rm restic -r /repo restore latest --target /restore
```
I file ripristinati compaiono in `$DATA_DIR/restore`: copiali al loro posto a servizi fermi.
Prova un ripristino una volta, quando va tutto bene, non il giorno in cui serve.

## Limiti

- Il disco accanto al server non è una copia fuori casa. Una seconda destinazione (disco a rotazione, o un servizio remoto con `restic copy`) non è ancora collegata al pannello.
- *Controlla struttura* usa `restic check`; *Verifica tutti i dati* usa `restic check --read-data`. Quest'ultimo legge tutto l'archivio, può essere lungo e non prova l'avvio delle applicazioni ripristinate.
- Il comportamento con disco collegato dopo l'avvio (propagazione `rslave`) dipende dal sistema host: provalo una volta collegando e scollegando il disco con il pannello aperto.

## Copia fuori sede

L'archivio sta sul disco di casa. Per una copia anche fuori casa (cloud, SFTP, altro disco) vedi [backup-remoto.md](backup-remoto.md); per sapere in anticipo se un disco sta per rompersi, [smart.md](smart.md).
