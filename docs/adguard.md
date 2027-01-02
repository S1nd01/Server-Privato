# AdGuard Home: DNS filtering (opzionale)

AdGuard Home è un'alternativa a Pi-hole; Unbound resta il resolver ricorsivo.
Il progetto Compose separato `homeserver-adguard` non modifica la configurazione
del server principale, il router, il DNS di sistema o le regole Tailscale.
L'immagine ufficiale è fissata alla versione v1.0.1 e al digest multiarch. Il wizard v1.0.1 richiede l'utente root nel container; manteniamo filesystem in sola lettura, nessun accesso al socket Docker, nessun mount host e soltanto le capacità NET_BIND_SERVICE e DAC_OVERRIDE (necessaria per i volumi inizialmente di nobody). Non equivale a un container privilegiato. Un passaggio a non-root dopo il wizard richiederebbe un ulteriore collaudo di proprietà e permessi. Aggiornarla esplicitamente
dopo aver verificato le note di rilascio.

## 1. Collaudo locale senza interrompere Pi-hole

Dalla radice del repository:

```bash
docker compose up -d unbound
python3 src/scripts/check-adguard-config.py
docker compose -p homeserver-adguard -f compose.adguard.yml up -d
docker compose -p homeserver-adguard -f compose.adguard.yml ps
```

Aprire http://127.0.0.1:8054 sul server. Da un altro PC utilizzare un tunnel SSH
(se SSH è già configurato): `ssh -L 8054:127.0.0.1:8054 utente@server`.
Nel wizard scegliere tutte le interfacce **del container**, porta web **3000**
(non 80) e DNS **53**. Creare un account amministrativo con password unica robusta.
L'interfaccia host rimane su localhost:8054; il DNS di prova è localhost:1053 TCP/UDP.
Non cambiare il router o Tailscale durante questa fase. DHCP deve restare disattivato.

## 2. Configurazione DNS

In Settings > DNS settings impostare come unico upstream `10.89.53.2:5335`
(Unbound esistente). Rimuovere gli upstream pubblici e lasciare vuoti i fallback.
Provare l'upstream prima di salvare. Non attivare DNSSEC presupponendo che Unbound
lo convalidi: il suo assetto va verificato separatamente. Disattivare EDNS Client Subnet.
Non attivare DoH/DoT o pubblicare altre porte in questa fase.

In Filters > DNS blocklists attivare AdGuard DNS filter; aggiungere gradualmente
una lista equilibrata, ad esempio HaGeZi Multi PRO:
https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/pro.txt
Non accumulare liste aggressive. Attivare protezione phishing/malware con liste
affidabili; le funzioni cloud opzionali di navigazione sicura/parentali richiedono
una valutazione privacy separata. Ridurre la conservazione dei query log, ad esempio
a 24 ore, oppure disattivarli dopo il collaudo.

Per un test riproducibile, impostare la modalità di blocco NXDOMAIN e aggiungere
temporaneamente una regola personalizzata `||blocked.example.com^`. Controllare:

```bash
dig @127.0.0.1 -p 1053 example.com A
dig @127.0.0.1 -p 1053 example.com A +tcp
dig @127.0.0.1 -p 1053 blocked.example.com A
dig @127.0.0.1 -p 1053 doubleclick.net A
```

Le prime due devono rispondere con NOERROR e un indirizzo; la terza deve
risultare bloccata nel Query Log (NXDOMAIN). La quarta dipende dalle liste
abilitate. Verificare anche la risoluzione di siti legittimi e rimuovere la regola di prova.
Il DNS non blocca pubblicità servite dal medesimo dominio del contenuto.

## 3. Migrazione definitiva (solo dopo i test)

Richiede Docker Compose >= 2.24.4, accesso locale al server, una finestra di
manutenzione e IP LAN fisso. Non eseguire da una sessione remota che dipende
dal DNS da sostituire. Fare una copia del file .env con permessi 600 fuori dal repo.
Assicurarsi che l'IP sia quello già distribuito ai client, che non sia 0.0.0.0,
e che non vi siano inoltri della porta 53 sul router.
Configurare un firewall host compatibile con le porte pubblicate da Docker
per consentire DNS TCP/UDP soltanto da LAN e percorso Tailscale autorizzato;
verificare dall'esterno che il resolver non sia pubblico. Le regole Tailscale
devono autorizzare il DNS ai client e riservare le interfacce admin agli amministratori.

1. Nel .env impostare `ADGUARD_DNS_BIND=IP_LAN_REALE`. Mantenere tutte le voci
   di COMPOSE_FILE esistenti (VPN inclusa) e aggiungere in coda
   `compose.pihole-web-only.yml`. Se COMPOSE_FILE non esiste, usare
   `COMPOSE_FILE=compose.yaml:compose.override.yml:compose.pihole-web-only.yml`.
2. Validare con `docker compose config --quiet` e `python3 src/scripts/check-adguard-config.py --production` (controlla IP privato e presenza sull'host); poi
   `docker compose up -d --force-recreate pihole` libera la porta 53 senza
   cancellare la configurazione di Pi-hole.
3. Avviare AdGuard sulla porta di produzione:

```bash
docker compose -p homeserver-adguard -f compose.adguard.yml -f compose.adguard.production.yml up -d
```

4. Verificare subito con `dig @IP_LAN_REALE example.com` e `dig @IP_LAN_REALE
   example.com +tcp` da LAN e, se configurato, da Tailscale. Controllare il
   Query Log e il blocco deterministico. Se il DNS precedente usava già questo
   IP, non serve cambiare il router. Verificare anche DNS IPv6 e DNS privato/DoH
   dei client: possono aggirare il filtro. Non aggiungere un DNS pubblico di
   riserva se si desidera filtraggio costante.

## 4. Rollback

Fermare prima AdGuard in produzione:

```bash
docker compose -p homeserver-adguard -f compose.adguard.yml -f compose.adguard.production.yml stop adguard
```

Rimuovere solo `compose.pihole-web-only.yml` da COMPOSE_FILE e ripristinare
le impostazioni DNS originali (compreso router/Tailscale se cambiati). Eseguire
`docker compose up -d --force-recreate pihole unbound` e verificare il DNS
sull'IP LAN. Per tornare alla prova locale: `docker compose -p homeserver-adguard -f compose.adguard.yml up -d`.
Non usare `down -v` sul server: cancellerebbe i dati del progetto AdGuard.

## 5. Limiti e backup

- L'integrazione nel pannello, Docker Gate, Tailscale Serve e Restic non è ancora
  implementata. AdGuard si controlla con il proprio Compose e interfaccia locale.
- Il gruppo Pi-hole nel pannello controlla anche Unbound: non arrestarlo mentre
  AdGuard è il DNS della rete. Unbound è un punto singolo di guasto.
- Il progetto AdGuard usa due volumi Docker persistenti, non inclusi nel backup
  Restic attuale. Prima del passaggio definitivo esportare entrambi i volumi
  (configurazione e workdir) a container fermo e conservarli in un backup cifrato.
  Contengono hash password, regole e potenzialmente cronologia DNS.
- Non attivare DHCP, non pubblicare l'admin in LAN e non abilitare accesso DNS WAN.
- La CI controlla configurazioni, avvio iniziale e filtro DNS su un upstream simulato; upstream Unbound reale,
  firewall e migrazione vanno collaudati sul server.

Fonti: https://adguard-dns.io/kb/adguard-home/docker/
e https://adguard-dns.io/kb/adguard-home/running-securely/
