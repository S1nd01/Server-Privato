# Reti Docker

Ogni gruppo di servizi sta in una rete propria e vede solo i suoi vicini. Prima c'era una rete unica: un container compromesso (per esempio qBittorrent, che
scarica contenuti non fidati) poteva raggiungere Vaultwarden, i database e il pannello. Ora no.

| Rete | Chi c'è | Perché | Internet |
|---|---|---|---|
| `panel` | frontend, backend, Tailscale, Caddy, Uptime Kuma | il pannello, l’autorizzazione e il proxy d’ingresso | sì |
| `photos` | Immich server, riconoscimento, Tailscale, Caddy, Uptime Kuma | il riconoscimento scarica i modelli e Caddy inoltra le richieste | sì |
| `immich_db` | Immich server, Postgres, Redis | il database non parla con nessun altro | **no** (interna) |
| `media` | Jellyfin, Seerr, Maintainerr, Radarr, Sonarr, Tailscale, Caddy, Uptime Kuma | si chiamano tra loro; Caddy è il punto di ingresso HTTP | sì |
| `arr` | qBittorrent, Prowlarr, FlareSolverr, Bazarr, Recyclarr, Radarr, Sonarr, Tailscale, Caddy, Uptime Kuma | i download e chi li coordina | sì |
| `vault` | Vaultwarden, Tailscale, Caddy, Uptime Kuma | il proxy raggiunge Vaultwarden senza pubblicarne la rete | sì |
| `tools` | Pi-hole, Portainer, Unmanic, Beszel, Tailscale, Caddy, Uptime Kuma | interfacce di amministrazione | sì |
| `notify` | ntfy, Radarr, Sonarr, Diun, Tailscale, Caddy, Uptime Kuma, ntfy-telegram | chi scrive e pubblica le notifiche | sì |
| `files` | Copyparty, Tailscale, Caddy | scambio file e accesso WebDAV | sì |
| `sync` | Syncthing, Tailscale, Caddy | GUI via proxy e protocollo TCP via Tailscale | sì |
| `convert` | ConvertX, Tailscale, Caddy | rete interna per file non fidati | **no** (interna) |
| `romm` | RomM, Tailscale, Caddy | RomM esce su Internet per i metadati | sì |
| `dockerproxy_ro` | Diun, `docker-proxy-ro` | Diun legge container e immagini | **no** (interna) |
| `dockerproxy_rw` | Autoheal, `docker-proxy-rw` | Autoheal riavvia i container | **no** (interna) |
| `homeserver_dns` | Pi-hole, Unbound | DNS ricorsivo (invariata) | sì |

Radarr e Sonarr sono su tre reti perché fanno da ponte: parlano con i download (`arr`), con Jellyfin e Seerr (`media`) e con ntfy (`notify`).
Caddy è il proxy applicativo fidato e, per raggiungere gli upstream, è collegato alle reti dei servizi pubblicati. Non monta il socket Docker e non ha porte pubblicate sull’host. Tailscale Serve inoltra le porte HTTP a Caddy; la porta TCP 22000 di Syncthing resta un inoltro diretto.
Beszel agent usa la rete dell'host e non sta in nessuna di queste.

Cosa **non** si vede più, per esempio: qBittorrent, Prowlarr, FlareSolverr, Bazarr e Recyclarr non raggiungono Jellyfin, Vaultwarden, Immich, Pi-hole, il pannello né i proxy
del socket. Postgres e Redis di Immich li raggiunge solo il server di Immich. Vaultwarden lo raggiungono Tailscale, Caddy e Uptime Kuma.

## Aggiungere un servizio

1. Scegli la rete del gruppo a cui appartiene, o creane una nuova in fondo a `compose.yaml` (con una subnet fissa libera in `10.89.x.0/27`).
2. Dichiara `networks:` sul servizio: senza, finisce in una rete `default` che non deve più esistere.
3. Se va pubblicato da Tailscale, collega il servizio alla rete di Caddy e aggiungi il listener in `caddy/Caddyfile`.
4. Aggiungi la porta in `tailscale/serve.json`, puntando a `http://caddy:<porta>`, e la stessa porta nella sezione `TCP`.
5. Se Uptime Kuma deve controllarlo, aggiungi la sua rete anche a `uptime-kuma`.
6. Se deve scrivere su ntfy (notifiche, per esempio un bot Telegram), mettilo in `notify`.

Una porta su `127.0.0.1` non basta per essere raggiunti da un altro container: i container parlano tra loro per nome sulle reti condivise, non dalle porte pubblicate.

## Se qualcosa non si raggiunge

- Errore tipo «could not resolve host» o «connection refused» tra due servizi: controlla che abbiano **almeno una rete in comune** (`docker inspect <container> --format '{{json .NetworkSettings.Networks}}'`).
- Un monitor di Uptime Kuma sempre giù dopo aver aggiunto un servizio: manca la sua rete in `uptime-kuma`.
- Un servizio non pubblicato da Tailscale (pagina che non carica da `.ts.net`): manca la sua rete in `tailscale`.

## Controllo automatico

```bash
python3 src/scripts/check-config.py
```

Legge il compose risolto e verifica che reti, porte, backup, catalogo del pannello, Caddy e `tailscale/serve.json` non divergano: ogni upstream è raggiungibile, i monitor di Uptime Kuma funzionano, i download restano separati dai servizi sensibili, le porte host rispettano i vincoli di esposizione e solo i container previsti montano il socket Docker. Lanciarlo dopo ogni modifica al compose evita proprio gli errori che questa documentazione descrive.

## Indirizzi

Le subnet sono fisse (`10.89.10.0` - `10.89.19.0`) per un motivo: senza, Docker le sceglie da solo e, dopo una quindicina di reti, comincia a usare
`192.168.x.x`, cioè quella di casa. Se una coincide con una tua rete, cambia la subnet in `compose.yaml` e ricrea le reti (`docker compose down && docker compose up -d`).
`homeserver_dns` (`10.89.53.0/28`) ha indirizzi fissi per Unbound; vedi [unbound.md](unbound.md).
