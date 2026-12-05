# Storage Manager

Storage è una pagina amministrativa del pannello. GET /api/storage raggruppa
le cartelle per filesystem, mostra spazio disponibile e riserva Core, dischi
visibili in /sys/class/block, temperature e report SMART recenti del monitor
host. Non monta né formatta dischi e non apre dispositivi raw. Un dispositivo
visibile in sysfs non è necessariamente montato né dedicato alle librerie;
un mount nuovo sotto DATA_DIR può richiedere la ricreazione del backend.

GET /api/storage/entries/{root} mostra al massimo 100 file/cartelle del primo
livello (scansione limitata), solo per downloads, films, series, music, files, games, installers.
Niente percorsi arbitrari, accesso alle configurazioni o link simbolici.
Lo spazio è quello del filesystem, non la dimensione ricorsiva della cartella.

## Importare un download completo

1. Nel Download Center verifica che il torrent personale sia completo e
   fermalo, inclusa la condivisione. Seleziona Eco e attendi la transizione.
2. Scegli un file regolare e il percorso relativo alla cartella
   DATA_DIR/media/downloads/hs-personal. Il percorso è esatto, non un glob.
3. Esegui come utente Docker. Se il lock panel è protetto da root, usa
   sudo sullo stesso comando: dopo il lock e l'inventario Docker il
   processo abbandona i privilegi e copia come PUID:PGID. Una shell root
   diretta è rifiutata. Non cambiare i permessi di panel:

```bash
python3 src/scripts/storage-import.py films "Film di prova.mkv"
python3 src/scripts/storage-import.py films "Film di prova.mkv" --confirm-completed --apply
```

Destinazioni: films (media/Film), series (media/Serie TV), music (music).
Il comando importa un singolo file nella radice di destinazione. I nomi
di cartelle superiori non vengono conservati; per serie e album organizzare
poi i file a servizi fermi. È previsto per contenuti che sei autorizzato
a copiare e usare. Non identifica automaticamente film, serie o album.
Non verifica il completamento direttamente tramite il motore fermo:
la conferma è responsabilità dell'amministratore.

L'anteprima non scrive; --apply verifica Eco, inventario Restic, spazio
necessario e riserva, apre per descrittori senza seguire link simbolici,
copia in un file temporaneo, confronta SHA-256, pubblica con un link
atomico senza sovrascrittura. Serve un filesystem che supporti hard link
(come ext4). Originale e coda restano intatti. Non eseguire operazioni
Docker/Portainer o modifiche ai file in parallelo. In caso di interruzione
violenta può restare un .hs-import-*; verificarlo manualmente, nessuna
pulizia automatica. Il lock si coordina con Core e backup, non con software
esterno. L'hash prova uguaglianza della copia, non autenticità o sicurezza
del file. Nessuna scansione antivirus o esecuzione dei contenuti.

Dopo il successo attiva il modulo Film e serie o Musica e avvia la scansione
nativa della libreria. Il comando locale registra un evento di audit `storage.import.completed`
tramite il backend dopo la copia verificata (identificatore opaco, hash,
dimensione e destinazione; nessun percorso nel messaggio). Se l'Event Bus
non è disponibile, la copia resta riuscita e viene mostrato un avviso.
L'importazione automatica su evento e i destinatari applicativi dell'Event
Bus restano una fase successiva: download.completed da solo non autorizza una copia.

## Backup

Lo Storage Manager mostra lo stato del supporto Restic. Usa Backup per
inizializzazione, copia, struttura, verifica integrale e retention.
Le librerie grandi sono opt-in per non saturare il disco. Per i supporti
rimovibili e il ripristino verificato consulta [Restic](restic.md).


## Videogiochi e installer autorizzati

Preparazione non distruttiva, come utente del server:
```bash
./src/scripts/copyparty-setup.sh --libreria
./src/scripts/copyparty-setup.sh  # soltanto se manca la configurazione account
python3 src/scripts/core-admin.py prepare files --apply
```
Esegui prepare con il modulo files fermo. Attiva Scambio file dal Core.
Le directory sono `data/scambio/Videogiochi` e `data/scambio/Installer`.
Copyparty già monta data/scambio in /w; non servono mount aggiuntivi,
nuove porte o nuove regole Tailscale. L'account Copyparty esistente mantiene
i propri permessi, nessun accesso anonimo aggiunto. Se hai configurazioni
Copyparty personalizzate, verifica che entrambe le directory siano accessibili
solo agli account previsti. Usa la pagina Storage per consultare i file
o apri Copyparty HTTPS dalla tailnet sulla porta 3923. Da Copyparty puoi
caricare direttamente file e cartelle di software che hai diritto di
trasferire (ad esempio installer ufficiali, progetti personali, giochi
open source). Non viene avviato alcun installer sul server.

Importazioni locali di singoli file autorizzati, in Eco, dopo la conferma
di completamento, sono disponibili nelle destinazioni games e installers.
L'opzione --authorized è necessaria con --apply. Estensioni consentite:
pacchetti, archivi e immagini disco comuni. Nessuna estrazione automatica,
nessuna verifica di licenza, nessun antivirus: SHA-256 verifica solo
l'identità della copia. Le cartelle possono essere organizzate da Copyparty;
il comando copia un singolo file, non una directory. Il limite di spazio
del Core è preventivo per l'import, non una quota per upload Copyparty.
Le directory rientrano nel backup opzionale RESTIC_INCLUDE_FILES=1,
disabilitato di default. La copia su un altro dispositivo richiede che
Scambio file sia attivo; gli altri moduli applicativi restano spenti.
