# HomeServer Core v3 — primo pilota Linux

Il Core è il backend FastAPI già esistente, non una seconda piattaforma. Nessun Proxmox,
Kubernetes o nuovo socket Docker. La pagina Moduli legge l'inventario dei gruppi registrati.
La policy esclusiva è disabilitata di default e non altera i servizi al primo avvio.

## Prova controllata

1. Conservare una copia di .env e dei dati, verificare backup e accesso locale.
2. Aggiornare solo backend e frontend con `docker compose up -d --build backend frontend`.
3. Aprire Moduli come amministratore: consultare l'inventario in sola lettura.
4. Terminare le attività in corso, impostare CORE_EXCLUSIVE_ENABLED=1 nel .env
   e ricreare solo backend e frontend. La commutazione richiede conferma esplicita.
5. Selezionare Eco o un modulo. La pagina mostra il piano e poi lo stato della transizione.
   Si arrestano prima gli altri gruppi in ordine inverso; si avvia il gruppo richiesto
   nell'ordine delle dipendenze e si attende il controllo di salute Docker dove presente.

Un modulo è un insieme di container, non un singolo processo. I gruppi non inclusi
(DNS, Tailscale, Vaultwarden, Syncthing, monitoraggio, manutenzione, ecc.) non vengono
arrestati dal Core. Immich include il riconoscimento, per ora. Gluetun rimane una
dipendenza opzionale del gruppo download, non un modulo indipendente. Non si aggiungono
reti o porte. I moduli opzionali non ancora creati sono indicati come da predisporre.
L'API non crea, rimuove o riconfigura container; la predisposizione è locale.

## Contratto API

- GET /api/core: inventario, conflitti, ultimo lavoro
- GET /api/core/plan/{target}: piano senza effetti (target = id modulo oppure eco)
- POST /api/core/switch/{target}: 202 con conferma booleana true e plan_id ricevuto dal piano; un lavoro alla volta. Se l'inventario cambia, ripetere l'anteprima
- Tutte le rotte richiedono l'amministratore, ereditano l'autenticazione e le protezioni del pannello.
- In modalità esclusiva le vecchie azioni sui moduli e le vecchie modalità sono bloccate.
- Stato del lavoro in data/panel/core-transition.json; stopped.txt conserva gli arresti intenzionali.
  Dopo un crash un lavoro pendente viene marcato interrotto, non riprodotto.
- Un backup in corso blocca la transizione; l'arresto dei container è ordinato,
  ma questo pilota non rileva download, streaming o altre attività applicative.
  Non è un sistema transazionale: in caso di errore si arresta la sequenza,
  senza riavviare automaticamente altri moduli. Controllare inventario e log.

## Limiti e prossime fasi

L'esclusività vale per le azioni del Core, non per Docker CLI, Portainer,
Autoheal o aggiornamenti Compose. Un up generale può riaccendere i servizi:
usare solo aggiornamenti mirati durante la prova. La policy di boot esplicita è descritta sotto; non c'è ancora un rilevatore di attività o uno scheduler persistente.
I controlli Docker non garantiscono la disponibilità applicativa in assenza di healthcheck.
Il lock assume un solo processo backend; non eseguire aggiornamenti/azioni esterne
durante una transizione. Il Core usa il progetto Compose homeserver.
Il Download Center personale v1 è descritto in [download-center.md](download-center.md). La Music API v1 è descritta in [music.md](music.md). Non sono ancora presenti VPN autonoma,
trasferimento effettivo di file tra moduli o budget dinamici di risorse.

Per tornare alle azioni tradizionali: attendere la fine della transizione,
impostare CORE_EXCLUSIVE_ENABLED=0 e ricreare backend/frontend. Questo non
riaccende i servizi arrestati: riavviarli intenzionalmente dal pannello.

## Resource Manager (fase 2)

Il controllo di ammissione è abilitato di default nel container backend quando
si usa il Core. Legge MemAvailable, spazio sul filesystem dati e temperatura
CPU (se disponibile), più carico e alimentazione per il pannello. Dopo aver
arrestato gli altri moduli, prima del primo avvio, richiede il budget del
modulo più una riserva (512 MiB), almeno 20 GiB liberi e CPU sotto 85 °C.
Se non passa, nessun altro modulo viene avviato: il server può restare in Eco.
La mancanza di RAM o spazio misurabile blocca l'avvio; sensore termico
assente genera un avviso nella valutazione. CORE_REQUIRE_AC=1 richiede AC nota.
Le soglie sono configurabili nel .env. I budget sono prudenziali, da calibrare;
non sono riservazioni hardware, limiti cgroup, né un rilevatore di attività.
Non vengono applicati arresti termici automatici o per inattività.

## Predisposizione locale dei moduli e boot minimale

Da terminale del server, come utente Docker autorizzato (non tramite un endpoint
web), con .env e directory dati già preparati:

```bash
python3 src/scripts/core-admin.py prepare files
python3 src/scripts/core-admin.py prepare files --apply
```

Per Copyparty serve prima la configurazione generata da copyparty-setup.sh.
Per gli altri moduli sostituire files con l'id mostrato dal pannello.
Il comando legge il Compose effettivo, valida le dipendenze, crea solo il gruppo
selezionato senza avviarlo o ricrearlo e imposta restart=no. Non si amplia il
Docker Gate. Un modulo già attivo, un container estraneo o una dipendenza esterna
vengono rifiutati. Non eseguire contemporaneamente transizioni o altri comandi Docker.

```bash
python3 src/scripts/core-admin.py start-core
python3 src/scripts/core-admin.py start-core --apply
```

Avvia soltanto frontend/backend/Gate, Tailscale, Unbound, Pi-hole e ntfy,
usando le configurazioni e le credenziali esistenti. Non arresta gli altri
servizi già attivi; verificare prima configurazione di DNS e accesso remoto.
Per un collaudo solo locale bastano docker compose up -d --build frontend backend
(con dipendenze, senza --no-deps). La modalità esclusiva resta opt-in.

Per i moduli preesistenti, dopo avere selezionato Eco e verificato che tutti siano
fermi, eseguire `python3 src/scripts/core-admin.py boot-policy --apply`.
Imposta restart=no solo sui container applicativi esistenti. I servizi permanenti
mantengono la policy Compose. Al riavvio i moduli così predisposti rimangono
spenti, ma una ricreazione Compose fuori dal Core può ripristinare la vecchia
policy: ripetere boot-policy dopo le manutenzioni. start.sh rifiuta l'avvio
generale con CORE_EXCLUSIVE_ENABLED=1; Docker CLI e Portainer restano esterni
alla protezione. Non è ancora una policy di provisioning da browser.
La CI include un test Docker reale con container sintetici, senza i dati del server: verifica creazione selettiva, mancato avvio, idempotenza, rifiuto di un modulo attivo e restart=no.

## Moduli ritirati

Plex e Gaming (RomM) non sono più moduli del Core e non sono disponibili nel
catalogo del pannello o nelle nuove assegnazioni utenti. Se i vecchi container
esistono e sono attivi, il piano confermato Eco o di commutazione li arresta
in ordine (RomM prima del suo database); boot-policy disabilita anche il loro
riavvio automatico. I file, le librerie, i database, i vecchi profili Compose e
le rotte Tailscale legacy restano intatti per un eventuale recupero: non usare
i profili plex/romm, e non riavviare quei container da CLI/Portainer. Le rotte
legacy non rendono raggiungibile un container fermo. Nessuna cancellazione.

## Event Bus (fase 3)

La coda vive in data/panel/core-events.sqlite3, in SQLite con transazioni
BEGIN IMMEDIATE. Non richiede Redis, un broker o nuove porte. Il pannello
visualizza conteggi e ultimi eventi. Le commutazioni completed/failed/interrupted
registrano un evento di audit; se la registrazione fallisce il risultato Docker
resta valido e si registra l'errore nei log. La scrittura del job JSON e del
registro SQLite non è una singola transazione atomica.

Contratto del pilota (tutte le rotte admin; non ancora credenziali dei moduli):
- GET /api/core/events?limit=30 — storico, capacità e conteggi;
- POST /api/core/events/handoff — event_id UUID, artifact_id UUID, destination
  files/media/music. Origine fissa download, topic artifact.ready.
- POST /api/core/events/claim/{destination} — restituisce un messaggio o null;
- POST /api/core/events/receipt/{destination} — event_id, lease_token UUID e
  outcome ack/retry. Una consegna vale 120 secondi; scaduta, torna in coda.
  Dopo cinque tentativi falliti/scaduti il messaggio resta failed.

L'ID evento è la chiave di idempotenza: un invio duplicato identico non crea
nuovi lavori; stesso ID con contenuto diverso viene rifiutato.
Le consegne sono almeno una volta, non esattamente una volta: il futuro
destinatario deve deduplicare l'event_id prima dei propri effetti.
Il token di consegna è visibile soltanto nella risposta claim, non nello storico.
La capacità è 10000 righe; al limite il bus rifiuta nuovi eventi senza cancellare
messaggi pendenti. Archiviazione/pruning e rinnovo lease non sono ancora previsti.
Il file SQLite ricade nel backup panel già esistente; per una copia coerente
verificata fermare il backend o usare il backup SQLite, non copiare il file
durante scritture. Il bus non trasferisce dati, non apre percorsi, non scarica
file e non avvia moduli. music è solo un destinatario riservato.
L'ID artefatto verrà risolto dal futuro Storage Manager; oggi il contratto è
utilizzabile per prove manuali e adapter interni, non ancora per import reali.

## Foto e Film e serie API

[Foto e Film e serie](libraries.md) aggiunge pagine e bridge in sola lettura ai moduli Immich e Jellyfin/Seerr già presenti. I due bridge sono obbligatori nel rispettivo gruppo: passare per Eco e ripetere prepare per i gruppi già creati. Nessuna nuova porta. Le richieste Seerr verso il modulo download spento non sono ancora gestite tramite Event Bus.


### Compatibilità con job Restic precedenti al Gate

Il controllo di sicurezza dell'orchestratore usa il riepilogo Docker
(`containers(all=True)`) mentre detiene il lock dell'archivio. Un vecchio
`restic_job` fermo non impedisce più Eco o l'attivazione esclusiva se
l'ispezione per ID è negata dal Gate. Qualunque container chiamato
`restic_job` o etichettato `hs.restic` in stato diverso da created/exited
blocca la transizione; un errore dell'inventario blocca l'avvio.
Non si modifica il Gate, non si rimuove il vecchio job e non si cambia
la gestione dei backup. Il vecchio job può ancora richiedere manutenzione
se si tenta di consultare i log o sostituirlo dal pannello Backup.


### VPN API

La VPN è una dipendenza del modulo Download e non un modulo autonomo.
Lo stato viene esposto in sola lettura tramite `GET /api/vpn`, accessibile
agli amministratori. La policy `CORE_REQUIRE_DOWNLOAD_VPN=1` impedisce
l'avvio diretto di qBittorrent dal Core e l'aggiunta/avvio di torrent tramite
Download Center quando il namespace di rete o il healthcheck non sono
conformi. Non intercetta Docker CLI o WebUI esterne; non è un monitor
continuo. Provisioning e test con il provider reale: [VPN](vpn.md).


### Storage Manager e Restic

API Storage in sola lettura, file importati localmente da Eco, riserva
filesystem e integrazione Restic. La copia verificata non cancella la
sorgente e non è un destinatario automatico dell'Event Bus. Guida:
[Storage Manager](storage.md), [Restic](restic.md).


## Download HTTP

Il sottoprofilo `download_http` (JDownloader 2) è esclusivo rispetto a Download automatici. Vedi [JDownloader](jdownloader.md). Budget RAM 1280 MiB; GUI solo Tailscale HTTPS; policy VPN obbligatoria blocca l'avvio diretto.
