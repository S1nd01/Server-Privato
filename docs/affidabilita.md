# Affidabilità operativa: recovery, rollback e diagnostica

Questa guida distingue il backup dei file, la verifica offline degli artefatti e
il ripristino funzionale di un servizio. Nessuna verifica sintetica certifica i
dati reali del server. I target di seguito sono proposte da validare sull'hardware.

## Obiettivi RPO/RTO

RPO = perdita di dati massima accettabile; RTO = tempo massimo di indisponibilità.
La politica Restic resta manuale, con disco scollegato fra le copie.

| Servizio | RPO proposto | RTO proposto | Come validarlo |
|---|---:|---:|---|
| Vaultwarden | 24 ore | 2 ore | Backup coerente, login e allegato di prova |
| Pannello e configurazioni | 7 giorni | 2 ore | Login admin e standard, servizi e stato |
| Immich | 24 ore | 8 ore | Dump recente, import SQL e foto campione |
| DNS e accesso remoto | 7 giorni e dopo modifiche | 1 ora | DNS TCP/UDP e accesso da tailnet |
| Jellyfin e altri servizi | 7 giorni | 8 ore | Accesso e riproduzione/operazioni campione |

Il backup notturno Vaultwarden è locale e opzionale; non soddisfa da solo un
RPO fuori sede. Il target di 24 ore per Immich richiede copie quotidiane anche
dei file e dump recenti. Il default del pannello di 14 giorni è un promemoria,
non una garanzia. Ridurre BACKUP_WARN_DAYS se si adotta una frequenza più alta.
Annotare anche l'età della copia fuori sede. Non cambiamo automaticamente la
pianificazione né la retention del repository.

## 1. Verifica del ripristino reale (manuale)

Collegare il disco, verificare spazio libero e usare:

```bash
./src/scripts/verifica-ripristino.sh latest
```

Conservare il percorso restituito. Il backup del pannello contiene i dati sotto
`source/`, mentre le foto esterne possono essere in una directory distinta.
Non ripristinare sopra i volumi live. Verificare gli artefatti (può servire sudo
per leggere i file ripristinati come root):

```bash
sudo python3 src/scripts/audit-ripristino.py /percorso/data/restore/verifica.XXXXXX/source
```

Controlla integrità SQLite di account e Vaultwarden (copia del DB e dell'eventuale
WAL in directory temporanea) e decompressione completa dell'ultimo dump Immich.
Non stampa contenuti né credenziali. Verifica gzip non equivale a import SQL.
Un DB live copiato a caldo potrebbe risultare integro ma non essere coerente
con i file dell'applicazione; controllare timestamp e scegliere un dump coerente.
Se un servizio non è mai stato inizializzato usare `--require panel vaultwarden`
o l'elenco appropriato; le assenze restano visibili nel rapporto.

## 2. Prova di disaster recovery funzionale

Usare un secondo host/VM con rete isolata, progetto Compose diverso, directory
dati nuova, credenziali di test e porte locali non in conflitto. Non clonare
l'identità Tailscale o Syncthing su un secondo nodo attivo, non attivare
notifiche, download automatici o inoltri DNS del router. Conservare separatamente
.env cifrato, passphrase Restic e Vaultwarden, configurazione rclone e riferimenti
delle immagini: non sono tutti presenti in Restic.

1. Preparare l'host e i prerequisiti; registrare l'ora di inizio.
2. Ripristinare snapshot e verificare file con gli strumenti sopra.
3. Per Vaultwarden usare il dump coerente e gli allegati/chiavi; avviare una
   versione compatibile, provare login e allegato di test.
4. Per Immich usare la procedura di import del dump della versione in uso,
   su PostgreSQL vuoto isolato; verificare utenti e foto campione.
5. Per il pannello copiare la directory panel a backend fermo; verificare
   sessioni/ruoli e stato dei servizi. Non importare richieste reboot pendenti.
6. Verificare DNS e accesso remoto in rete di laboratorio; misurare il tempo
   fino al servizio effettivamente utilizzabile, non solo il tempo Restic.

Registrare data, commit, snapshot ID, età del dato recuperato, tempo effettivo,
servizi verificati, anomalie e risultato. Dati esclusi (media, ROM, database
RomM, scambio Copyparty, ecc.) richiedono una strategia distinta. Non
considerare il disaster recovery concluso se una prova applicativa manca.

## 3. Aggiornamenti e rollback

Prima di ogni aggiornamento: leggere note di rilascio, verificare backup
completo recente e preferire un servizio/gruppo alla volta. Da terminale locale:

```bash
python3 src/scripts/checkpoint-immagini.py
python3 src/scripts/checkpoint-immagini.py --apply
```

Il checkpoint salva commit, immagini effettive e stato running dei servizi
del progetto in `backups/rollback/<timestamp>/` (ignorato da Git).
Crea tag locali che conservano le immagini anche se latest cambia. Non salva
.env, segreti o dati. Conservare il file .env e il codice precedente a parte.
Non eseguire docker image prune -a o rimuovere i tag di rollback.

Aggiornare solo i servizi scelti, rispettando le dipendenze; ad esempio
`docker compose pull jellyfin` e `docker compose up -d jellyfin`.
Controllare health, log, accesso e funzioni. Evitare aggiornamenti indiscriminati.

Se serve un rollback delle immagini, riportare prima codice e .env alla
configurazione compatibile. Preservare tutti i file Compose effettivi
(override, VPN, ecc.) e aggiungere per ultimo il checkpoint. Esempio base,
da adattare a COMPOSE_FILE e al progetto originale:

```bash
docker compose -f compose.yaml -f compose.override.yml \
  -f backups/rollback/TIMESTAMP/images.json config --quiet
docker compose -f compose.yaml -f compose.override.yml \
  -f backups/rollback/TIMESTAMP/images.json up -d --no-build --pull never --no-deps jellyfin
```

Usare solo il gruppo di servizi effettivamente aggiornato e già in esecuzione
prima del guasto (manifest.json); per gruppi con DB rispettare dipendenze e
compatibilità. Il downgrade dell'immagine **non** annulla migrazioni database:
se incompatibile, fermare il gruppo e ripristinare i dati pre-aggiornamento
in un ambiente separato prima di sostituirli. Non esiste un rollback universale
sicuro automatico. Il checkpoint è locale e non protegge dalla perdita del disco.

## 4. Misurazioni hardware

```bash
python3 src/scripts/report-operativo.py --rpo-hours 168
docker stats --no-stream
./src/scripts/smart-check.sh --stampa
```

Il report restituisce JSON locale con carico, RAM/swap, occupazione del
filesystem dati, stato container e indicazione di età dell'ultimo backup
completo registrato. Non stampa le configurazioni o le credenziali. Lo
stato locale può essere obsoleto o relativo a un archivio precedente: verificare
lo snapshot effettivo quando il disco è disponibile.

Misurare a riposo e durante backup, import foto, transcodifica e download;
non avviare stress test sul server in produzione. Controllare temperatura con
Beszel o strumenti host e consumi reali con misuratore alla presa. Annotare
picchi CPU/RAM, swap, spazio, OOM, temperature, tempi di restore e watt a riposo
e sotto carico. Soglie iniziali proposte: filesystem oltre 80% da monitorare,
oltre 90% da gestire subito; RAM disponibile bassa e swap in crescita da
diagnosticare. Adattare soglie termiche all'hardware.

## 5. Frequenza proposta

Backup secondo RPO dei servizi, verifica file mensile, prova applicativa
trimestrale e dopo modifiche importanti, diagnostica prima e dopo aggiornamenti.
Le scadenze non sono automatizzate in questo branch.
