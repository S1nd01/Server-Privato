# Setup di Pi-hole: dispositivi in casa e fuori casa

Guida completa alla configurazione di Pi-hole come DNS per tutti i tuoi dispositivi, a casa e da fuori con Tailscale. Per l'installazione base vedi [pihole.md](pihole.md).

## Cosa fa e cosa non fa

Pi-hole è un server DNS: quando un dispositivo chiede "qual è l'indirizzo di questo sito?", Pi-hole rifiuta i nomi di pubblicità, tracker e siti dannosi.

- **Blocca:** domini di pubblicità, tracker, telemetria, malware (a seconda delle liste).
- **Non blocca:** pubblicità servite dallo stesso dominio del contenuto (per esempio gli annunci di YouTube), né i pop-up che il sito apre da sé. Per quelli serve un blocco nel browser (vedi [Pop-up](#pop-up-e-pubblicità-che-passano-comunque)).

## Schema

```
Telefono/PC ──(Tailscale)──▶ container tailscale ──▶ Pi-hole (10.89.29.2:53, rete Docker privata)
Dispositivi di casa ───────(DHCP/DNS del router)───▶ Pi-hole
```

Solo le richieste DNS passano dal server: le pagine le scarica il dispositivo direttamente dalla sua connessione.

## 1. Prerequisiti

- Pi-hole attivo (`docker compose up -d pihole`), interfaccia locale `http://127.0.0.1:8053/admin` oppure `https://<nome>.ts.net:8053/admin`.
- Il server ha un **IP fisso** sulla LAN (prenotazione DHCP nel router: *Rete domestica → Rete → il dispositivo → "Assegna sempre lo stesso indirizzo IPv4"*).
- Nel `.env`:
  ```
  PIHOLE_DNS_BIND=192.168.178.36    # l'IP del server, non 127.0.0.1
  # Web: sempre localhost:8053, accesso remoto via Tailscale
  ```
- Prova locale:
  ```bash
  dig @192.168.178.36 doubleclick.net +short    # deve rispondere 0.0.0.0
  ```

Su Ubuntu/Linux Mint la porta 53 su `0.0.0.0` va in conflitto con il resolver di sistema (127.0.0.53): per questo si usa l'IP della LAN.

## 2. Dispositivi in casa

Imposta il DNS dal router, così tutti i dispositivi usano Pi-hole senza configurarli uno a uno.

Fritz!Box → *Rete domestica → Rete → Impostazioni di rete → Impostazioni IPv4* → **Server DNS locale** = IP del server → Applica. I dispositivi prendono il nuovo DNS al prossimo rinnovo (riconnetti il Wi-Fi).

Se il server è spento, la rete di casa non risolve i nomi. Un secondo DNS nel router attenua il problema, ma alcuni dispositivi lo useranno anche a Pi-hole acceso, saltando il blocco.

## 3. Fuori casa, con Tailscale

Il container Tailscale resta in modalità userspace; non serve un secondo Tailscale sul sistema ospite. Il DNS remoto passa direttamente sulla rete Docker `tailscale_dns` (solo Pi-hole e Tailscale), anziché rientrare dalla porta pubblicata sull'IP LAN del computer. Unbound resta sulla sua rete separata. Questo elimina la dipendenza dal bind LAN per il percorso remoto, ma non elimina i possibili timeout di netstack.

**Prima di iniziare:** lavora dal terminale fisico del server, non da SSH via Tailscale. Disattiva Override DNS servers e rimuovi il vecchio nameserver dalla console. Mantieni MagicDNS. Se il router usa Pi-hole, assicurati di avere un DNS di emergenza per il computer del server e per il dispositivo da cui gestisci la console. L'host deve poter risolvere i domini di Tailscale e l'upstream di Pi-hole non deve puntare a se stesso. TS_ACCEPT_DNS=false impedisce al container Tailscale di accettare il DNS del tailnet, ma non sostituisce un DNS host funzionante.

1. Salva il .env fuori dal repository, con permessi 600, e controlla che la subnet 10.89.29.0/29 non coincida con una rete locale o Docker esistente. Modifica solo la route di Pi-hole nel .env, mantenendo eventuali altre route intenzionali:
   ```
   TS_ROUTES=10.89.29.2/32
   ```
   PIHOLE_DNS_BIND resta l'IP LAN se vuoi servire anche i dispositivi di casa; altrimenti può restare 127.0.0.1. Non impostare 0.0.0.0.
2. Applica dal terminale locale (non usare down -v e conserva DATA_DIR/tailscale):
   ```bash
   docker compose config --quiet
   docker compose up -d --force-recreate pihole tailscale
   docker exec tailscale tailscale status
   docker exec tailscale tailscale debug prefs | grep -A5 AdvertiseRoutes
   docker exec tailscale nslookup example.com 10.89.29.2
   docker exec tailscale tailscale serve status
   ```
   Verifica la nuova route e la risposta DNS interna; se manca, non procedere. Controlla che il nodo conservi il nome e l'IP originali.
3. Console Tailscale: Machines → homeserver → Edit route settings: approva 10.89.29.2/32 e disapprova la vecchia route LAN se non serve ad altro. Nelle regole di accesso consenti ai client autorizzati soltanto TCP/UDP 53 verso 10.89.29.2; non lasciare regole più ampie che consentano la porta 80 (admin HTTP) o altre porte su quell'indirizzo. Le regole sono additive: un grant/ACL restrittivo non annulla un allow-all esistente. Mantieni i grant necessari per le porte HTTPS del nodo homeserver. Non attivare Funnel.
4. **Prima dell'override** prova da un altro dispositivo collegato a Tailscale su hotspot/dati mobili, non sulla LAN del server. Su Windows:
   ```powershell
   tailscale ping homeserver
   Resolve-DnsName example.com -Server 10.89.29.2 -DnsOnly
   Resolve-DnsName example.com -Server 10.89.29.2 -DnsOnly -TcpOnly
   Test-NetConnection homeserver -Port 443
   ```
   Su Linux, abilita l'accettazione delle subnet route sul client (non sul server) se serve e prova `dig @10.89.29.2 example.com` e `dig @10.89.29.2 example.com +tcp`. Verifica anche una query bloccata nel Query Log e che la porta 80 diretta non sia accessibile dai client. Solo a test superati, configura 10.89.29.2 come nameserver globale e attiva Override DNS servers. Ripeti i test senza specificare il nameserver.
5. Se hai anche Tailscale nativo sul server, dal terminale fisico verifica che `tailscale ip -4` (host) e `docker exec tailscale tailscale ip -4` (container) identifichino due nodi distinti. Ferma temporaneamente solo il servizio host: `sudo systemctl disable --now tailscaled`. Ripeti tutti i test remoti prima di disinstallare il pacchetto nativo (su Debian/Linux Mint: `sudo apt remove tailscale`, controllando la lista dei pacchetti). Non eliminare il nodo homeserver o il volume del container. Se necessario, prima della disinstallazione riattiva l'host con `sudo systemctl enable --now tailscaled`. Rimuovi dalla console soltanto il vecchio nodo host dopo avere verificato che il container funzioni.

**Ripristino:** se un test DNS o HTTPS fallisce, disattiva Override DNS servers e rimuovi il nameserver 10.89.29.2; dal client Windows puoi anche usare `tailscale set --accept-dns=false` temporaneamente (riattiva dopo il ripristino). Ripristina la variabile TS_ROUTES precedente o lasciala vuota se non servono route; disapprova la nuova route. Se occorre ricreare Tailscale, fallo dal terminale locale preservandone lo stato. Non riattivare l'override finché il DNS non risponde da fuori casa. Se persiste un timeout UDP in userspace anche su questo percorso, valuta un override kernel dedicato in una modifica separata, non la reinstallazione automatica del client host.

### Se il server è spento

Con l'override attivo e Pi-hole come solo nameserver, i dispositivi non risolvono i nomi finché il server è spento. Soluzioni:

- **Android:** nell'app Tailscale → *Impostazioni → DNS* → disattiva **Use Tailscale DNS settings**. Tailscale resta acceso e raggiungi comunque i servizi, ma usi il DNS normale.
- **PC:** disattiva Tailscale o, nelle impostazioni dell'app, l'uso dei DNS della rete.
- **Non aggiungere un secondo nameserver pensando che faccia da ripiego.** Secondo la documentazione Tailscale, quando fa da proxy interroga tutti i nameserver in parallelo e usa la risposta più veloce, senza garantire l'ordine né un failover: il blocco diventerebbe incostante.

## 4. Test

Esci dalla rete di casa: dati mobili sul telefono, oppure PC collegato all'hotspot.

**Samsung / Android**
1. Tailscale acceso. *Wi-Fi spento.*
2. *Impostazioni → Connessioni → Altre impostazioni di connessione → DNS privato* → **Automatico** o **Disattivato**.
3. Chrome → *Impostazioni → Privacy e sicurezza → Usa DNS sicuro* → disattivato.
4. Apri `http://doubleclick.net`: non deve caricarsi.
5. Pagina di prova: `d3ward.github.io/toolz/adblock.html`.

**PC Windows**
1. Tailscale acceso, PC sull'hotspot.
2. `nslookup doubleclick.net` → deve rispondere `0.0.0.0` (il server mostrato può essere `100.100.100.100`: è il resolver interno di Tailscale).
3. Disattiva Tailscale e rifai il comando: ora risponde un IP reale.
4. Nel browser, disattiva il DNS sicuro (DoH), che salta Pi-hole.

**Verifica in Pi-hole**: `https://<nome>.ts.net:8053/admin` → *Query Log*. Le richieste arrivate da Tailscale compaiono tutte con lo stesso client (l'indirizzo della rete Docker): riconosci il dispositivo dal dominio, non dall'IP.

**Connessione diretta o relay** (con il telefono collegato):
```bash
docker exec tailscale tailscale ping <nome-dispositivo>
```
`via <IP>:<porta>` = diretta; `via DERP(...)` = passa da un relay (più lenta).

## 5. Liste di blocco

Pi-hole parte con una lista base. Per bloccare di più, aggiungi liste nell'interfaccia: *Lists* (in Pi-hole 6) → incolla l'indirizzo → *Add*, poi *Tools → Update Gravity*.

Esempi di liste (HaGeZi, adblock format accettato da Pi-hole 6):

| Lista | Indirizzo | Note |
|---|---|---|
| Pro (consigliata) | `https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/pro.txt` | Equilibrata, rischio di blocchi sbagliati basso-moderato |
| Pop-Up Ads | `https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/popupads.txt` | Domini usati da pop-up e redirect pubblicitari |

Più liste = più blocco e più rischio che qualche sito o app smetta di funzionare. Se succede, nel *Query Log* trovi il dominio bloccato e lo sblocchi con *Allow*. Evita le liste "aggressive" (come Pro++) se non vuoi correggere a mano i falsi positivi.

## Pop-up e pubblicità che passano comunque

Pi-hole lavora a livello di DNS e non vede le finestre che un sito apre. Nessuna sua opzione blocca "ogni finestra che non sia quella aperta". Per quello servono:

- il **blocco pop-up del browser** (attivo di default in Chrome e Firefox);
- un'estensione come **uBlock Origin** (Firefox, anche su Android; Chrome ne ha versioni limitate dalla sua politica sulle estensioni);
- la lista *Pop-Up Ads* qui sopra, che ne riduce parecchi a livello di DNS.

Le pubblicità servite dallo stesso dominio del contenuto (YouTube, alcuni siti di notizie) non si bloccano con il DNS.

## Problemi osservati

- **Pagine lente fuori casa, con la connessione del server lenta.** Ogni pagina fa decine di richieste DNS: se il server sta su un Wi-Fi debole (latenze di secondi) le pagine sembrano "non caricarsi". Sistema con un collegamento via cavo (Ethernet o powerline) e controlla con `dig @<IP> prova$RANDOM.org | grep 'Query time'` (sotto 100 ms va bene).
- **qBittorrent che satura la linea** alza la latenza per tutti, DNS compreso. Metti limiti di velocità in qBittorrent (circa 70-80% della banda, soprattutto in upload) e tienilo spento quando non serve.
- **Messaggi `netstack: UDP session ... timed out` nel log di Tailscale** (`docker logs tailscale`): le richieste DNS dal container verso Pi-hole non ricevono risposta. Verifica il percorso con `docker exec tailscale nslookup example.com 10.89.29.2`. In modalità userspace il traffico UDP verso la rete è gestito da Tailscale in software; se il problema persiste, valuta un override del container in modalità kernel (con `/dev/net/tun` e capacità di rete), da collaudare separatamente.
- **Nome duplicato `homeserver-2`:** nella console Tailscale esiste una voce vecchia `homeserver`, offline. Eliminala da *Machines*.
- **Impostazioni che saltano Pi-hole:** DNS privato di Android su un nome host, DNS sicuro (DoH) del browser, VPN di terze parti.
