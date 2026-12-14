# Host isolato: Pannello e Jellyfin

Il branch contiene un primo profilo a due container **di prova**: il progetto
DNS e, in un progetto separato, l'host con nginx, API del Pannello, Jellyfin, ntfy e Syncthing.
Non usare questo profilo per sostituire il Compose di produzione.

Il Pannello riusa login, sessioni e permessi dell'applicazione. Un account
standard abilitato a Jellyfin può aprirlo; gli amministratori possono gestire
i tre processi senza collegare il socket Docker. Il socket UNIX interno
espone soltanto quattro operazioni, solo per Jellyfin, ntfy e Syncthing. Il backend, nginx e
Jellyfin usano utenti diversi; i due HTTP di prova sono pubblicati soltanto
su loopback. Non viene montato alcun percorso della produzione.

## Collaudo

```bash
export DNS_PILOT_PASSWORD="$(openssl rand -hex 24)"
export HOST_PILOT_SYNC_PASSWORD="$(openssl rand -hex 24)"
docker compose -f compose.dns.yml build dns
docker compose -f compose.host.yml build host
unset DNS_PILOT_PASSWORD HOST_PILOT_SYNC_PASSWORD
./host/smoke-test.sh
```

Il test crea utenti temporanei e usa i progetti Compose con nomi distinti,
sulle porte locali 18088, 18096, 12586 e 18384 per l'host e 15353 per il DNS. Verifica
homepage, login, collegamento dichiarato dal pannello, web UI di Jellyfin,
permessi e avvio/arresto/riavvio di Jellyfin. ntfy nega le pubblicazioni anonime;
Syncthing richiede accesso, non carica cartelle e disattiva discovery e relay. Poi esegue `down` solo
per il progetto host e verifica una risoluzione DNS via UDP e TCP. Alla fine
rimuove soltanto i volumi temporanei del test.

## Prima della sostituzione del server attuale

- Portare Immich con PostgreSQL, estensione vettoriale, Redis e ML mantenendo
  versioni e procedure di backup/ripristino; verificare un ripristino su copie.
- Portare Tailscale Serve e verificare da un dispositivo connesso, senza
  registrare la stessa identità Tailscale in parallelo.
- Portare o sostituire gli altri servizi del catalogo, backup a richiesta,
  statistiche e aggiornamenti. Il controllo Docker globale non è un sostituto
  del controllo dei processi; alcuni strumenti oggi monitorano Docker stesso.
- Verificare che ogni ruolo conservi i suoi permessi, progettare i limiti di
  risorse e i controlli di isolamento che erano distinti per container.
- Prima della produzione, fare il backup verificato e conservare un percorso
  di ritorno alla configurazione precedente. Provare le porte LAN e il DNS
  con host spento senza rendere la porta DNS raggiungibile da Internet.


Per vedere cosa resta, da una copia che può risolvere la configurazione Compose:

```bash
docker compose --profile '*' config --format json | python3 host/coverage.py
```

Per una verifica prima del passaggio aggiungere `--require-complete`: fallisce
anche se funzionalità essenziali di un servizio elencato non sono ancora coperte.
Jarvis e altri progetti Compose separati richiedono un inventario a parte.

## Tailscale nel container host

L'immagine contiene il demone Tailscale in modalità userspace, senza
`/dev/net/tun` né socket Docker. La modalità predefinita è `off`. Il smoke
test usa `offline`: solo socket UNIX, identità in memoria, nessuna iscrizione
al tailnet e nessun endpoint pubblicato. Il test copre anche le porte diverse
che il Pannello restituisce a localhost e al dominio Tailscale.

Il test remoto è separato. Solo su una nuova istanza di prova con un volume
Tailscale vuoto, avviare l'host con `HOST_PILOT_TAILSCALE_MODE=manual`, quindi:
```bash
docker compose -f compose.host.yml exec -u tailsvc host \
  tailscale --socket=/run/host-tailscale/tailscaled.sock up \
  --hostname=homeserver-pilot --accept-dns=false
# Completare il login nel tailnet di collaudo; non riusare i dati del nodo reale.
docker compose -f compose.host.yml exec -u tailsvc host host-tailscale-serve
```

Serve è autorizzato dallo script solo sul nome distinto `homeserver-pilot`.
Pubblica nel tailnet Pannello (443), Jellyfin (8096), ntfy (2586) e Syncthing
(8384); non attiva Funnel, non annuncia subnet e non modifica il DNS di casa.
HTTPS e i permessi del tailnet vanno verificati da un altro dispositivo
prima della migrazione reale. Riferimento: [Tailscale userspace](https://tailscale.com/docs/concepts/userspace-networking).

## Pilota Immich

Il prototipo affianca Immich 3.3.3, PostgreSQL 14 con VectorChord e Valkey ai
servizi già presenti nel container host. L'interfaccia di prova di Immich
ascolta sul Dell solo su localhost:12283. PostgreSQL non pubblica porte e
Valkey usa soltanto un socket Unix. La password del database è generata al
primo avvio del volume di prova e non è inclusa nel repository.

Il collaudo carica un PNG generato in memoria, ricrea il container e confronta
l'originale recuperato. In questo profilo non vengono montati i dati del
server reale. Il riconoscimento facciale e la ricerca semantica sono
disabilitati; ripristino di un backup reale, migrazione delle librerie e
test con Tailscale restano fuori da questa fase.
