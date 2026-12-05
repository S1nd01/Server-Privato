# Download HTTP — JDownloader 2

Motore gratuito per contenuti autorizzati. Nella pagina Download ci sono
due viste: qBittorrent e JDownloader. Il Core attiva **un solo modulo**
alla volta: Download HTTP ferma l'intero gruppo torrent/Arr, riducendo
il carico sul Dell. Lo stato del container è nel pannello; coda e progressi
reali sono nella GUI nativa raggiungibile da HTTPS Tailscale (porta 5800).
Nessun servizio MyJDownloader necessario. Nessun API remoto o legacy abilitato
dal Core. Il login JDownloader è separato dal login del pannello.

## Installazione
Da un terminale **locale**, in Eco e senza backup attivi:
```bash
sudo apt install apache2-utils
python3 src/scripts/core-admin.py prepare download_http --apply
docker compose up -d --build --force-recreate docker-gate backend frontend
docker compose up -d --no-deps --force-recreate tailscale
```
Il prepare crea solo i due percorsi dedicati e, alla prima esecuzione,
chiede una password per admin con htpasswd bcrypt; non modifica
password esistenti. Non avvia container. Il Gate riceve solo il nome
aggiuntivo in allowlist, nessun nuovo endpoint Docker. La ricreazione
Tailscale è necessaria per la nuova rete jd e serve.json: interrompe
momentaneamente le connessioni remote. Non eseguirla da una sessione
che dipende esclusivamente da Tailscale. Non usare down -v o up globale.
Verifica le ACL/grants della tailnet: porta 5800 solo amministratori;
non configurare Funnel. Nessuna porta host. Il proxy termina HTTPS
Tailscale e usa TLS con certificato locale non verificato verso il
container, come Portainer. La rete jd è condivisa solo con Tailscale.

## Primo avvio
Attiva Download HTTP dalla pagina Moduli. Resta attivo il controllo
termico a 85 °C (o soglia già configurata), riserva disco e RAM.
Java ha heap 384 MiB, container 1 GiB e 1 CPU. L'init dell'immagine usa
root per preparare l'ambiente; l'applicazione gira con USER_ID/GROUP_ID.
Root filesystem read-only, tmpfs, no socket Docker, nessun privilegio
aggiunto, nessuna porta VNC pubblicata, terminale/file manager web spenti.
Apri la vista JDownloader 2 in Download, poi Apri stato download.

Prima di inserire URL:
- Settings > General: cartella /output, 1 download simultaneo, verifica
  avvio automatico disattivato.
- Settings > Archive Extractor: disabilita l'estensione e l'estrazione
  dopo download; non attivare Event Scripter o API legacy.
- Lascia MyJDownloader scollegato se non serve.
Questi settaggi sono manuali, non bloccati a livello Docker. Non eseguire
pacchetti sul server. Controlla la capacità: il Resource Manager effettua
una verifica prima dell'avvio, non impone una quota sugli scaricamenti.
La configurazione e la coda persistono; niente estrazione o import
automatici da parte del Core. Ferma e verifica la coda prima di cambiare
modulo. Gli aggiornamenti interni di JDownloader restano possibili.

## Storage
I file stanno in data/media/downloads/jdownloader (esclusi da Restic).
Storage mostra Download HTTP. In Eco, per un file autorizzato completato:
```bash
python3 src/scripts/storage-import.py games --source http "cartella/demo.zip"
sudo python3 src/scripts/storage-import.py games --source http "cartella/demo.zip" --authorized --confirm-completed --apply
```
Se il lock richiede sudo anche per anteprima, usa sudo sullo stesso
comando; la copia abbandona root. Il comando copia un file, non cartelle,
verifica SHA-256 e conserva l'originale. Dopo, attiva Scambio file.
Le configurazioni cfg e webauth-htpasswd entrano nel backup Restic in Eco.

## VPN
Tailscale protegge la GUI, non l'uscita Internet dei download. Non modifica
la configurazione Gluetun/qBittorrent. Se CORE_REQUIRE_DOWNLOAD_VPN=1,
il Core rifiuta l'avvio HTTP anziché aggirare la policy. Un exit node
richiederebbe un altro dispositivo e una configurazione di routing
specifica per i container; non configurato. Non è un servizio di anonimato.

## Collaudo
Usa un piccolo file di prova autorizzato, verifica progresso nella GUI
e poi l'integrità della copia. Test automatici: configurazione, Core
esclusivo, rifiuto policy VPN, storage, build. Il primo avvio reale e
l'accesso TLS attraverso la tailnet vanno verificati sul server.

La CI include anche un avvio reale con immagine fissata, verifica del processo Java, endpoint TLS e presenza dell'account di test; non autentica un browser nella tailnet e non prova un download reale.

## File Hosting Manager

La terza scheda di Download Center analizza localmente nel browser fino a 50 URL (uno per riga), distingue magnet v1, indirizzi con possibile file diretto e pagine web, indica il dominio, elimina duplicati esatti e segnala errori di formato. La compatibilità del plugin e la disponibilità reale non sono deducibili dall’URL; verificarle nella UI nativa di JDownloader. Il pannello non visita URL, non risolve redirect, non invia link al backend, non archivia le liste, non scarica o avvia moduli. Per contenuti autorizzati è possibile copiare gli indirizzi HTTP(S) validi dopo conferma esplicita, quindi usare LinkGrabber in JDownloader. La diagnostica è una guida manuale, non legge i log del motore. Nessun nuovo endpoint, porta, credenziale, relay o privilegio. Il digest OCI multiarchitettura nella configurazione predefinita consente al runtime di selezionare la variante nativa; eventuali override esistenti in .env restano invariati.
