# Pilota DNS: Pi-hole e Unbound in un solo container

`compose.dns.yml` è un progetto autonomo di collaudo, **non** una sostituzione di
`compose.yaml`. Può essere provato in parallelo senza fermare Homeserver né
cambiare il router. Non usa le directory o le credenziali della produzione.

- Unbound ascolta soltanto su `127.0.0.1:5335` **dentro** il container.
  Pi-hole usa quell'indirizzo come unico upstream.
- Il pilota pubblica solo DNS TCP/UDP su `127.0.0.1:15353` del Dell.
  Non pubblica la UI, non apre la porta 53 del Dell, non esporta la porta 5335.
- Se uno dei processi si arresta, l'intero container può ripartire con
  la sua politica di riavvio. Docker inoltra la richiesta di spegnimento
  al processo che gestisce Pi-hole e Unbound.

## Prova locale

Da un checkout pulito, con Docker Compose, OpenSSL, Python 3 e dig disponibili:

```bash
export DNS_PILOT_PASSWORD="$(openssl rand -hex 24)"
docker compose -f compose.dns.yml build dns
unset DNS_PILOT_PASSWORD
./dns/smoke-test.sh
```

Il test crea un progetto temporaneo con un volume vuoto e controlla che
Pi-hole punti a Unbound, che non ci siano reti condivise o porte extra e che
una risoluzione da cache fredda funzioni via UDP e TCP. La rete di test deve
poter inviare query DNS ricorsive in uscita. Il test elimina solo i propri dati
temporanei; non esegue `down` sul progetto Homeserver.

## Prima della migrazione reale

1. Eseguire un backup ripristinabile della configurazione e dei dati esistenti,
   inclusi Pi-hole e stato Tailscale. Lasciare intatto il Compose attuale.
2. Verificare su una copia la migrazione della configurazione Pi-hole; provare
   risoluzione non in cache, nomi locali, blocchi e restart con il solo
   progetto DNS attivo. Non puntare il DHCP al pilota.
3. Definire il container `host`, mantenendo utenti, dati e versioni dei
   servizi, porte HTTPS e identità Tailscale. I comandi del Pannello per singolo
   servizio richiederanno un controllo dei processi con permessi limitati, non
   il semplice riuso delle chiamate ai container Docker.
4. Concordare il passaggio della porta 53 alla nuova istanza. Se falliscono
   DNS, Pannello o accesso da telefono, rilasciare le nuove porte e riavviare
   la configurazione precedente con i suoi dati intatti.

Il container `host` e la migrazione della produzione non fanno parte di
questo pilota.
