# Sicurezza

Obiettivo realistico: un server in casa, raggiungibile da fuori **solo** via Tailscale. Nessuna misura qui è
"a prova di tutto": sono protezioni concrete contro gli errori e gli attacchi più probabili.

## Account del pannello

Il pannello autentica gli utenti con username e password. L’admin gestisce il server. Gli utenti standard possono soltanto elencare e aprire i servizi loro assegnati. Il backend applica queste autorizzazioni a ogni chiamata protetta. La [guida agli account](account.md) copre installazione, recupero e migrazione.

Le password sono salvate con Argon2id e salt univoci. Le sessioni scadono dopo 12 ore e usano un cookie `Secure`, `HttpOnly` e `SameSite=Strict`. Nel database rimane l’hash della chiave casuale di sessione. Le richieste di scrittura del browser richiedono anche l’header `X-HomeServer-Request` e il limite ai tentativi di password è di 10 per minuto per account e 100 per minuto per sorgente. Il riavvio dell’host richiede una conferma con la password admin.

## Rete

- Il pannello è pubblicato solo su `127.0.0.1:8088`: dalla LAN non si raggiunge, nemmeno con un account attivo.
- Sul router non si apre **nessuna** porta. Tailscale fa uscire il server verso la tua rete privata: da fuori
  ci si entra solo con un dispositivo che hai approvato nel tuo account Tailscale.
- Tutte le porte dei servizi sono pubblicate su `127.0.0.1`: nemmeno la rete di casa le vede. Fanno eccezione solo Jellyfin e Seerr, che seguono
  `LAN_BIND_ADDR`: mettilo all'IP del server (meglio di `0.0.0.0`) solo se serve (es. TV, un familiare) e limita le porte con il firewall.
  Prima c'era un unico `BIND_ADDR` per tutti: con `0.0.0.0` apriva in LAN anche Unmanic e Maintainerr (senza password), qBittorrent e gli arr.
- Il DNS di Pi-hole ascolta su `127.0.0.1` finché non decidi diversamente (`PIHOLE_DNS_BIND`).
- Radarr, Sonarr, Prowlarr e qBittorrent sono pubblicati da `tailscale/serve.json` sulle porte 7878, 8989, 9696 e 8080: sono pannelli di amministrazione. Limita queste porte agli amministratori mediante le regole del tailnet (vedi [esempio Grants](tailscale-access.md)); il login del pannello non protegge gli URL diretti.
  Imposta in ciascuno un utente e una password al primo accesso (docs/seerr.md). Il Seerr raggiungibile da Tailscale usa gli utenti di Jellyfin.
- Unmanic e Maintainerr non chiedono password di serie: stanno su `127.0.0.1` e si raggiungono solo da Tailscale. Beszel e il suo agente non pubblicano nulla in più
  (socket condiviso); l'agente monta il socket Docker (vedi *Socket Docker* sotto: il `:ro` non lo rende innocuo).
- Unbound sta su una rete Docker privata (`10.89.53.0/28`) condivisa solo con Pi-hole e non pubblica porte. La nuova rete interna `tailscale_dns` collega solo Tailscale e Pi-hole, per una route opzionale `10.89.29.2/32`. I client devono avere accesso soltanto alla porta 53 TCP/UDP di quell'IP (nessun grant ampio che abiliti l'admin HTTP); vedi [setup Pi-hole](setup-pihole.md). Non attivare l'override prima del collaudo remoto.
- Tailscale, Pi-hole e Unbound non si fermano né si riavviano dal pannello: sono servizi critici. La manutenzione resta disponibile dal terminale locale.
- Sulla WSL con rete "mirrored": non usare `-DefaultInboundAction Allow`; con `LAN_BIND_ADDR=127.0.0.1` non serve aprire nulla.
- Gli indirizzi `.ts.net` finiscono nei registri pubblici dei certificati (Certificate Transparency): il nome è visibile,
  i contenuti no. Non metterci nomi che non vuoi rendere pubblici.

## Reti Docker

Ogni gruppo di servizi sta in una rete propria (mappa e motivi in [reti.md](reti.md)). Un container compromesso vede solo i vicini del suo gruppo: qBittorrent,
Prowlarr e FlareSolverr, che trattano contenuti non fidati, non raggiungono Vaultwarden, Jellyfin, i database né il pannello. Postgres e Redis di Immich
stanno su una rete interna, senza Internet. Tailscale e Uptime Kuma sono gli unici a entrare in più reti (uno pubblica, l'altro controlla): sono i punti da proteggere di più.

## Socket Docker

Chi parla con `/var/run/docker.sock` controlla la macchina: può creare un container che monta `/` e leggere o scrivere qualsiasi file. Il flag `:ro` sul volume **non**
cambia nulla: limita il file del socket, non le richieste che ci passano sopra.

| Container | Accesso | Come |
|---|---|---|
| Backend del pannello | limitato, per regole | tramite `docker-gate`: avvia/ferma i container del pannello, due `exec` fissi, il job di backup |
| Portainer | completo | solo su richiesta (`docker compose --profile admin-tools up -d portainer`) |
| Beszel agent | sola lettura filtrata | socket Unix dedicato fornito da `beszel-proxy` |
| Diun | lettura di container e immagini | tramite `docker-proxy-ro` |
| Autoheal | elenco e riavvio dei container | tramite `docker-proxy-rw` |

**`docker-gate`** (`src/docker-gate/gate.py`, solo libreria standard) sostituisce il socket per il backend. Un proxy che filtra solo per percorso non basterebbe: il backend
deve poter creare il container dei backup, e chi può creare *un* container qualsiasi può montare `/` e diventare root. Il filtro guarda quindi anche il **corpo** delle richieste:

- avvio, arresto, riavvio e statistiche per i container di `GATE_CONTAINERS` (allineati a `services.py` da `check-config.py`). I log dei container gestiti sono limitati a 200 righe senza aggiornamento continuo. Il job di backup conserva il suo accesso ai log;
- creazione di container: solo l'immagine di Restic, solo i montaggi previsti (percorsi presi dalle variabili d'ambiente, con il loro modo `ro`/`rw`), nessun privilegio, nessuna rete diversa da quella di serie, solo comandi Restic su `/repo`; ogni container creato riceve l'etichetta `hs.gate=1`, con cui il filtro riconosce i propri;
- `exec`: solo `/vaultwarden backup` in Vaultwarden e `tailscale status --json` in Tailscale; anche l'avvio di un exec già creato si verifica interrogando Docker;
- tutto il resto (immagini, volumi, reti, eventi, build, copia di file, rimozione di altri container) riceve `403`.

Sta su una rete interna (`dockerproxy_api`) con il solo backend, `read_only`, `cap_drop: ALL`. Le regole sono provate contro un Docker vero con lo stesso SDK del backend:
`python3 -m pytest src/docker-gate/test_gate.py` (le prove con Docker si saltano se non c'è un demone). I rifiuti compaiono nei log: `docker logs docker-gate`.

I due proxy (`tecnativa/docker-socket-proxy`) per Diun e Autoheal stanno su reti interne, senza Internet e raggiungibili solo da Diun e da Autoheal rispettivamente. Lasciano passare solo le
chiamate elencate in `compose.yaml` e rifiutano il resto: creare container, `exec`, volumi, reti, immagini.

Limiti da conoscere:
- **`docker-gate` filtra inspect:** restituisce soltanto i metadati usati dal pannello; log e label possono comunque contenere dati sensibili.
- **Non provato su un Raspberry** (provato su un demone Docker x86 con l'SDK del backend). Le regole sono quelle dell'API Docker di oggi: un cambio di SDK o di versione che aggiunga campi al corpo di creazione viene **rifiutato** (fallisce in modo sicuro) e si vede nei log; la correzione è in `CREATE_KNOWN` o `HOSTCONFIG_KNOWN`.
- Un proxy per Diun e Autoheal toglie la scrittura, **non la lettura**: con `CONTAINERS=1` si leggono i dettagli di ogni container, comprese le variabili d'ambiente (e quindi le password passate così).
- `ALLOW_RESTARTS` consente anche `stop` e `kill` di qualsiasi container: un Autoheal compromesso può fermare i servizi, non prenderne il controllo.
- **Beszel agent usa un proxy di sola lettura via socket Unix.** Rimane in rete host per le statistiche delle interfacce; non ha il socket Docker diretto. Il proxy non consente azioni, log o accesso ai file dei container.
- Un servizio compromesso con il socket completo (Portainer e i proxy stessi) resta una superficie critica.


## Servizi aggiunti: scambio file, sincronizzazione, convertitore, VPN, copia fuori sede

- **Copyparty** ([scambio-file.md](scambio-file.md)): condivide solo `data/scambio`; un solo account, nessun accesso anonimo; configurazione in sola lettura e obbligatoria per partire; `read_only`, nessuna capacità, utente non root. Sulla LAN (se abiliti `COPYPARTY_BIND_ADDR`) il traffico è HTTP.
- **Syncthing** ([syncthing.md](syncthing.md)): scoperta globale, relay, UPnP e scoperta in LAN spenti; la porta 22000 non è pubblicata sul computer (la inoltra Tailscale); utente e password impostati da `syncthing-setup.sh`.
- **ConvertX** ([convertx.md](convertx.md)): elabora file non fidati, quindi rete interna senza Internet, nessuna porta, tetti di CPU/RAM/processi, file cancellati dopo 24 ore, spento di serie.
- **gluetun** ([vpn.md](vpn.md)): è l'**unico container con `NET_ADMIN`** (firewall e tunnel). Sta solo in `arr`; la chiave WireGuard è un segreto in un file con permessi 600, non una variabile; `check-config.py` impedisce che altri container ottengano `NET_ADMIN` o privilegi.
- **rclone** ([backup-remoto.md](backup-remoto.md)): l'archivio è montato in sola lettura; gira come root con la sola capacità `DAC_OVERRIDE` (per leggere i file di Restic, che sono di root); vive nella rete `backup_out`, senza altri container. La sua configurazione (credenziali del servizio remoto) sta in `data/rclone`, fuori dal backup. Limite: se il server è compromesso, il remoto segue il locale: servono versioni o blocco degli oggetti sul servizio remoto.
- **Controllo dischi** ([smart.md](smart.md)): è uno script sul computer, non un container: nessun accesso ai dischi in più per un servizio.

## Altri indurimenti dei container

`no-new-privileges` (il processo non può ottenere più privilegi di quelli con cui parte) è attivo su frontend, backend, Diun, Autoheal, `docker-gate` e i due proxy del socket. Nginx risolve il backend a ogni richiesta
e il backend ha un controllo di salute con riavvio automatico (Autoheal), come il frontend.

Il ponte Telegram (`ntfy-telegram`, [telegram.md](telegram.md)) nasce già con `read_only`, `cap_drop: ALL` e `no-new-privileges`, utente non root, nessuna porta e una sola rete (`notify`); i suoi token stanno in `data/telegram` (permessi 600, montata in sola lettura) e quello di ntfy è di sola lettura.

Cose che ho **scelto di non fare**, con il motivo:
- **Backend senza root.** Rimane UID 0 per compatibilità con i permessi del vecchio volume panel, ma non monta il socket Docker e ha solo DAC_OVERRIDE, filesystem read-only e mount dati ridotti. Migrare UID/GID richiede una verifica dei permessi dell'installazione.
- **`read_only`, `cap_drop: ALL` e `no-new-privileges` su tutto il resto.** Per le immagini `linuxserver`, Pi-hole e Postgres dipendono da come l'immagine cambia utente e da dove scrive (`/run`, `/tmp`, `/etc`):
  senza provarli uno per uno rischiano di rompere un servizio che oggi funziona, a fronte di un guadagno piccolo (le porte sono già locali e le reti separate). Si possono introdurre un servizio alla volta, con una prova a casa.

## Schermata iniziale e video esterno

La schermata iniziale ([schermata-iniziale.md](schermata-iniziale.md)) riproduce un video HLS da Mux. Conseguenze, da sapere:

- **La CSP si apre, ma solo per questo:** `media-src` e `connect-src` ammettono `blob:` (il video HLS passa da un MediaSource) e `https://*.mux.com`. Restano `'self'` `script-src`, `style-src` e `worker-src`, e non c'è `unsafe-inline`. `connect-src` vale per tutto il pannello, non solo per la schermata iniziale: finché la regola c'è, uno script iniettato potrebbe contattare `*.mux.com`, che però non è un canale utile a chi non lo controlla.
- **Privacy:** a ogni apertura della schermata iniziale il browser contatta Mux, che vede IP e orario. Chi è già autenticato non la vede e non fa la richiesta.
- **Disponibilità:** se Mux non risponde, lo sfondo resta nero. Non blocca l'accesso.
- **Non verificato:** da qui non potevo raggiungere Mux, quindi `https://*.mux.com` è la forma larga che copre manifest e segmenti ma non è stata confermata sui nomi reali degli host. Se il video non parte a casa, guarda la console del browser: una violazione CSP indica l'host da aggiungere.
- Per eliminare del tutto la dipendenza: video locale, vedi [schermata-iniziale.md](schermata-iniziale.md#il-video).

## Credenziali dimenticate

Il recupero passa **solo dal terminale del server** (`./src/scripts/recupera-credenziali.sh`, guida in [credenziali.md](credenziali.md)). La scheda **Accessi** del pannello mostra dove sta
ogni credenziale e il comando da lanciare, ma non rivela e non reimposta nulla: se potesse, chi compromette l’accesso amministrativo del pannello avrebbe in più anche tutte le altre password.
Le uniche password in chiaro sul server sono quelle che i servizi richiedono così: `PIHOLE_PASSWORD` e `IMMICH_DB_PASSWORD` nel `.env` (permessi 600) e i due file delle passphrase dei backup nella tua home.
La password admin del pannello e il token di `/admin` di Vaultwarden sono conservati come hash, e la password master di Vaultwarden non esiste sul server.

## Cifratura nei vari punti

| Cosa | Come |
|---|---|
| Vault delle password | AES-256 lato client (Bitwarden), Vaultwarden vede solo dati cifrati |
| Backup di Vaultwarden | AES-256 (GnuPG simmetrico) con passphrase da file, integrità verificata |
| Connessione a Vaultwarden | HTTPS di Tailscale (certificato valido); dal server stesso solo `localhost` |
| Accesso da fuori | Tailscale: tunnel WireGuard cifrato (ChaCha20-Poly1305) + HTTPS con certificato valido |
| Backup Restic | AES-256 (CTR) con autenticazione Poly1305-AES; la passphrase sta in un file a parte |
| Immich | HTTP in LAN; da fuori casa passa da Tailscale in HTTPS |

## Promemoria

- Aggiorna le immagini (`docker compose pull`) e Windows/Ubuntu: la maggior parte dei buchi reali sono lì.
- Nel pannello di Tailscale disattiva la scadenza della chiave del server (altrimenti dopo 180 giorni si scollega).
- Salva la passphrase di Restic anche fuori dal server: senza, i backup sono illeggibili.
- Il backup Restic parte solo dall'amministratore e il disco esterno va scollegato a lavoro finito: collegato di continuo non protegge da ransomware o scariche (docs/restic.md).
- Account Vaultwarden creato ⇒ `VW_SIGNUPS=false`. Master password lunga e unica, con 2FA.

## Plex (opzionale)

Profilo `plex`, di solito spento ([plex.md](plex.md)). Rete `media`, nessuna rete con contenuti non fidati. L'immagine ufficiale parte come
root e passa al vostro utente: capacità limitate a `CHOWN`, `SETUID`, `SETGID`, `DAC_OVERRIDE` e `FOWNER`, `no-new-privileges`, libreria in
sola lettura. Dipende da plex.tv per l'accesso. L'accesso remoto integrato di Plex (porta aperta sul router) non va usato: da fuori casa
solo Tailscale. `check-config.py` verifica profilo, capacità, montaggi e porta.

## RomM (opzionale)

Profilo `romm`, di solito spento ([romm.md](romm.md)). Due container: RomM (reti `romm` con Internet e `romm_db`) e MariaDB (solo `romm_db`,
interna). Nessuna porta sul computer, accesso solo da Tailscale. Streamyfin ([streamyfin.md](streamyfin.md)) è solo un'app client e non
aggiunge nulla al server. `check-config.py` verifica profili, reti, montaggi (solo `data/romm`) e assenza di porte.

## Hardening del ramo security

I job Restic locali sono senza rete e il gate valida i comandi completi, i montaggi e le variabili; non inoltra ulteriori richieste sulla connessione Docker. La retention minima è sette snapshot (non sostituisce una copia immutabile). La porta web Pi-hole è vincolata a localhost; il DNS resta configurabile. Le registrazioni Vaultwarden sono chiuse per impostazione predefinita: per il primo account abilitarle esplicitamente e richiuderle subito. I valori già presenti nel .env non vengono sovrascritti.

**Correzione alla sezione Rete:** serve.json pubblica anche i pannelli amministrativi arr, qBittorrent, Portainer, Unmanic e Maintainerr nella tailnet. Gli account del pannello non autorizzano i singoli URL. Configurare Grants restrittivi nella console Tailscale, riservare le porte amministrative ai dispositivi fidati, attivare MFA sul provider di identità e verificare che Funnel sia disattivato. Non è possibile applicare questi criteri dal repository senza conoscere identità e dispositivi reali.

Il socket diretto di Beszel agent e i mount di dati personali/passphrase nel backend sono stati rimossi. Rimangono i segreti accessibili via Diun/Autoheal e i log; il servizio data-probe dispone di mount in sola lettura ma non ha rete o socket Docker. Verificare Beszel sul server dopo l'aggiornamento. Portainer resta un servizio privilegiato su richiesta. Verificare anche la versione Docker, le regole del firewall (incluse quelle Docker), il router e i backup remoti immutabili.

Per la procedura di verifica operativa e gli audit CVE vedere [audit-operativo.md](audit-operativo.md).

## Separazione del backend dai dati

`hs_data_probe` è un processo senza rete e senza socket Docker. Monta i dati e l'archivio in sola lettura e risponde su un socket Unix con un insieme fisso di metadati: esistenza delle origini, stato del disco, presenza del dump Immich, data degli snapshot, spazio e permessi base. Non accetta percorsi arbitrari, non restituisce contenuti. Il backend monta soltanto il socket e il proprio volume panel, con filesystem read-only. Se il probe non risponde, le operazioni di backup falliscono senza partire; le statistiche disco possono essere temporaneamente assenti. La passphrase è montata soltanto nei job Restic, non nel pannello. Verificare su Linux reale la propagazione dei mount del disco esterno.

## Disponibilità DNS e isolamento dei pannelli

Pi-hole e Unbound, come Tailscale, non possono essere arrestati o riavviati dal pannello/Docker Gate; la manutenzione resta possibile dal terminale. Lo stato salvato non deve spegnerli al boot. Il controllo DNS richiede un resolver alternativo indipendente dall'host: vedi [setup Pi-hole](setup-pihole.md). Il limite login è per account normalizzato (10 tentativi/minuto) più un limite aggregato per sorgente (100/minuto); non ci si fida di intestazioni identitarie non verificate. Portainer resta amministrazione Docker completa: limitarlo agli amministratori con le Grants della tailnet, non pubblicarlo su Internet e non usare un account condiviso.
