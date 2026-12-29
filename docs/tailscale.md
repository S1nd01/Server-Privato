# Tailscale e Caddy (accesso privato da telefono e PC)

Tailscale crea una rete privata tra i dispositivi **senza aprire porte sul router**, senza DDNS e funziona anche con CGNAT. Tailscale Serve termina HTTPS con il certificato `.ts.net`; le porte HTTP dei servizi vengono inoltrate al reverse proxy Caddy. Caddy applica i permessi degli account del portale prima di raggiungere i servizi che supportano questo controllo. Il pannello principale resta servito da nginx sulla porta 443. La porta TCP 22000 di Syncthing resta un inoltro TCP diretto, perché non è traffico HTTP.

## Preparazione (una volta sola)

1. Crea un account gratuito su https://login.tailscale.com.
2. **Settings, DNS**: attiva *MagicDNS* e, più in basso, *HTTPS Certificates*. Senza questo non c'è HTTPS.
3. **Settings, Keys, Generate auth key**: lascia le opzioni di default (puoi spuntare *Reusable* se pensi di rifare il setup). Copia la chiave.
4. Nel `.env` del server: `TS_AUTHKEY=<la chiave>` (e, se vuoi, `TS_HOSTNAME=homeserver`).
5. `docker compose up -d --build --remove-orphans`
6. Nell'elenco **Machines** del pannello Tailscale, per `homeserver` scegli *Disable key expiry*, altrimenti dopo 180 giorni il server si scollega.
7. Togli `TS_AUTHKEY` dal `.env`: serve solo al primo avvio.

Senza chiave: apri il pannello (http://localhost:8088, sezione Rete) e usa il pulsante *Accedi a Tailscale*.

## A casa

Il server e' raggiungibile con lo stesso indirizzo `https://<nome>.ts.net` anche dalla rete di casa: basta che il dispositivo
abbia Tailscale acceso. Per un dispositivo senza Tailscale (per esempio una TV con Jellyfin) serve `BIND_ADDR=0.0.0.0` nel
`.env` e il suo indirizzo `http://IP-del-server:8096`, senza HTTPS.

## Sul telefono

1. Installa l'app **Tailscale** e accedi con lo stesso account.
2. Apri nel browser l'indirizzo `https://homeserver.<tuarete>.ts.net` (lo vedi nel pannello, sezione Rete, con il pulsante Copia).
3. Installa il pannello come app: vedi `pwa.md`.

| Indirizzo | Servizio |
|---|---|
| `https://<nome>.ts.net` | Pannello |
| `https://<nome>.ts.net:2283` | Immich |
| `https://<nome>.ts.net:8096` | Jellyfin |
| `https://<nome>.ts.net:8443` | Vaultwarden |
| `https://<nome>.ts.net:8053/admin` | Pi-hole |
| `https://<nome>.ts.net:5055` | Seerr (richieste di film e serie) |
| `https://<nome>.ts.net:7878` | Radarr |
| `https://<nome>.ts.net:8989` | Sonarr |
| `https://<nome>.ts.net:9696` | Prowlarr |
| `https://<nome>.ts.net:8080` | qBittorrent |
| `https://<nome>.ts.net:9443` | Portainer |
| `https://<nome>.ts.net:6767` | Bazarr |
| `https://<nome>.ts.net:3001` | Uptime Kuma |
| `https://<nome>.ts.net:2586` | ntfy |
| `https://<nome>.ts.net:8888` | Unmanic (compressione video, senza autenticazione) |

L'elenco è nel file `tailscale/serve.json`: per pubblicare un nuovo servizio aggiungi una riga in `TCP` e una in `Web`
(`"Proxy": "http://<nome-container>:<porta>"`), poi `docker compose up -d tailscale`. Un servizio che parla gia' HTTPS con
certificato autofirmato (Portainer) usa `https+insecure://`.

**Autorizzazione centralizzata:** le porte HTTP passano da Caddy, che verifica la sessione del portale e il grant del servizio tramite il backend prima di inoltrare le richieste protette. Immich, Jellyfin, Vaultwarden, Plex, qBittorrent, ntfy e Copyparty mantengono invece l’autenticazione nativa per non interrompere app mobili, client API e WebDAV. Per questi servizi il permesso del portale non è un controllo aggiuntivo: usa gli account e i token dell’applicazione. Il valore del cookie `hs_session` viene redatto da Caddy prima dell’inoltro all’upstream.

## Da sapere

- Il pannello è raggiungibile da qualunque tuo dispositivo nella rete Tailscale: resta protetto dal token.
- Se `docker compose exec tailscale tailscale serve status` non elenca le 14 porte, il file `serve.json` non è stato letto: controlla `docker compose logs tailscale`.
- Il nome `.ts.net` compare nei registri pubblici dei certificati (si vede che esiste, non cosa contiene).
- Il container usa la modalità "userspace": non serve `NET_ADMIN`, ma il server stesso non vede gli altri dispositivi (basta per questo uso).
- Per usare il server come uscita (exit node) o raggiungere la LAN di casa servono impostazioni in più: non sono attivate.
