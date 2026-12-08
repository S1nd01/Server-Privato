# Accesso remoto: Grants e privilegi minimi

Non sostituire alla cieca la policy del tailnet. Salvala prima e usa l'editor della console Tailscale con un secondo dispositivo e accesso fisico al server. Il pannello HomeServer controlla le sue API, non i servizi raggiunti direttamente sulle porte Serve.

## DNS

Approva solo la route necessaria `10.89.29.2/32` del nodo container. Per i membri autorizzati, il grant DNS deve contenere soltanto `tcp:53` e `udp:53`; una regola più ampia già esistente può annullare la restrizione di fatto, perché le autorizzazioni si sommano. Non consentire HTTP diretto al resolver. Non usare Funnel e non aprire porte WAN sul router.

## Esempio da adattare, non una policy da applicare integralmente

Sostituisci l'IP di esempio con quello reale del container e l'email con gli amministratori della tua tailnet. Se i membri non devono tutti usare il filtro o i servizi utente, sostituisci `autogroup:member` con i gruppi autorizzati. Mantieni le altre regole intenzionali, elimina le autorizzazioni generalizzate che rendono inutili queste restrizioni e verifica prima di salvare.

```json
{
  "hosts": { "homeserver": "100.64.0.10" },
  "groups": { "group:homeserver-admins": ["admin@example.com"] },
  "grants": [
    { "src": ["autogroup:member"], "dst": ["10.89.29.2"], "ip": ["tcp:53", "udp:53"] },
    { "src": ["autogroup:member"], "dst": ["homeserver"], "ip": ["tcp:443", "tcp:2283", "tcp:8096", "tcp:5055"] },
    { "src": ["group:homeserver-admins"], "dst": ["homeserver"], "ip": ["tcp:8053", "tcp:7878", "tcp:8989", "tcp:9696", "tcp:8080", "tcp:9443", "tcp:6767", "tcp:3001", "tcp:8888", "tcp:8090", "tcp:6246"] }
  ]
}
```

Aggiungi esplicitamente le altre porte di `tailscale/serve.json` ai gruppi che ne hanno bisogno (Vaultwarden, Plex, Syncthing ecc.). Non concedere Portainer ai membri standard: quando in funzione ha accesso completo al socket Docker. Gli account dei servizi e i loro controlli di autenticazione restano necessari. Gli utenti che condividono la stessa identità Tailscale non possono essere distinti tramite il gruppo di account.

Con la policy effettiva, prova da client autorizzato: DNS TCP/UDP, HTTPS del pannello, rifiuto della porta 80 diretta del resolver. Da un account non amministratore prova anche il rifiuto delle porte amministrative. Verifica che il DNS indipendente resti raggiungibile a server spento (vedi [setup Pi-hole](setup-pihole.md)).

Fonti: https://tailscale.com/docs/reference/syntax/grants e https://tailscale.com/docs/features/access-control/grants/grants-explained.
