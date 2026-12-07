# Unificazione di homeserver-data/ e data/

La directory canonica è `data/` nella root del progetto. Entrambe le directory sono ignorate da Git. Lo script non modifica il file .env e non cancella mai l'origine.

## Prima della migrazione

1. Eseguire un backup indipendente delle due directory (e del .env, delle passphrase e dei dati su dischi esterni). Verificare che sia ripristinabile.
2. Verificare che DATA_DIR nel .env sia il percorso assoluto della directory data/ del progetto e che nessun altro percorso punti a homeserver-data/. Se l'installazione attiva usa ancora homeserver-data/, NON cambiare DATA_DIR alla cieca: fermare i servizi, verificare gli altri percorsi, le credenziali dei database e i backup, poi aggiornare i riferimenti con attenzione.
3. Sul server locale Linux, sospendere le operazioni di backup, sincronizzazione e gli altri processi host che scrivono nelle due directory. Lo script controlla i container attivi sul Docker locale rootful; non può bloccare i processi esterni o un daemon rootless/remoto.
4. Annotare i servizi/profili attualmente attivi, poi fermarli senza rimuovere i volumi.

```bash
docker compose --profile '*' stop
sudo python3 src/scripts/unifica-dati.py
```

La simulazione confronta i file omonimi tramite SHA-256, tipo e metadati base. Se ci sono conflitti non copia nulla. I file utente in media, photos, scambio e sync possono essere uniti solo se non confliggono. Per ogni altro gruppo (incluse configurazioni, database, identità, backup Restic) due alberi popolati devono essere identici; una destinazione con sole directory vuote è accettata. I mount annidati e i file speciali sono rifiutati. Non vengono seguiti link simbolici.

## Applicazione

```bash
sudo python3 src/scripts/unifica-dati.py --apply
```

Usa rsync con conservazione di proprietari, permessi, hardlink, ACL e xattr dove supportati. Copia soltanto gli elementi mancanti, senza sovrascrivere file esistenti. Rilegge e verifica i contenuti dopo la copia. Serve spazio per entrambe le copie. Un'interruzione può lasciare una copia parziale: l'origine resta integra; non riavviare servizi prima della verifica e ripetere la simulazione. Per gli stati applicativi parziali può essere necessario ripristinare la destinazione dal backup prima di riprovare.

## Dopo

Verificare il risultato, poi riavviare solo i servizi/profili precedentemente in uso. Controllare i database e le credenziali (in particolare Immich, Vaultwarden, Pi-hole e Tailscale), accessi, dati, backup e ripristino. La directory homeserver-data/ resta intatta: archiviarla fuori dal progetto soltanto dopo tutte le verifiche e non cancellarla automaticamente. Le differenze di ACL/xattr nei file preesistenti e la coerenza applicativa dei database richiedono controlli separati. Non usare rsync --delete per risolvere i conflitti.

Se le directory sono in percorsi diversi, usare `--source /percorso/homeserver-data --destination /percorso/data` sia in simulazione sia in applicazione. DATA_DIR deve coincidere con la destinazione assoluta. Eseguire la procedura dalla console locale (o da un accesso indipendente dal servizio Tailscale del progetto): fermare il gruppo può interrompere la connessione remota e il DNS della rete.
