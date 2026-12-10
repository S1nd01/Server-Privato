# JARVIS — integrazione sperimentale su Linux Mint

## Decisione architetturale

Il branch `feat/jarvis-assistant` deriva da `pc-linux`. Linux Mint rimane
il sistema operativo host; Docker Compose, FastAPI, il pannello e Tailscale
restano l'infrastruttura di riferimento. Proxmox VE non è una GUI per Docker:
il lavoro nel branch `feat/proxmox-infrastructure` resta separato, utilizzabile
in una futura migrazione a un hypervisor. Non installare Proxmox su Mint.

L'interfaccia originale proviene da https://github.com/adewaskar/jarvis
(licenza MIT, commit 9ae5ec846b6b20a17b2d264e699d6234c4284b23).
La build usa npm ci e il lockfile upstream; l'immagine base Node è ancora
un tag, da fissare a digest prima del rilascio stabile. Nessun segreto VITE_*.

## Fase 1 — pilot isolato

Il Compose dedicato è intenzionalmente **standalone**: non combinarlo con
`compose.yaml` o con gli override del server. Ha progetto e rete separati.
Non modifica servizi, pannello, porte Tailscale, Docker Gate o backup esistenti.
Non monta directory host, socket Docker, .env, Vaultwarden o dati del server.
Il volume Docker jarvis-home conserva soltanto lo stato dell'utente del pilot,
non una memoria conversazionale completa. L'agente non ha Bash né strumenti
nativi di scrittura abilitati; i connettori account/MCP esterni e il controllo
browser/camera sono disattivati. La rete ha uscita Internet per Anthropic e
la ricerca: non è un isolamento di rete completo dall'host/LAN.

### Avvio (da verificare sul server)

Servono Docker Engine con Compose v2 e le porte locali 5173 e 8787 libere.
Limiti iniziali: 1,5 GiB RAM, 2 CPU per il runtime, da calibrare; la build
può richiedere più RAM. Non sono state ancora eseguite build o prove su Mint.

```bash
git fetch origin
git switch feat/jarvis-assistant
docker compose -f compose.jarvis.yml --profile jarvis config --quiet
docker compose -f compose.jarvis.yml --profile jarvis build
```

Per il primo test usare una chiave Anthropic dedicata, con limiti di spesa,
se disponibile. Il pilot non richiede una chiave al build. L'uso di una chiave
API può comportare fatturazione separata dall'abbonamento Claude. Il login
Claude Code con abbonamento, supportato dal progetto originale, va verificato
e configurato separatamente nel container: non si monta la home dell'host.
Non incollare la chiave nel repository o in chat.

```bash
read -rsp 'Chiave Anthropic: ' JARVIS_ANTHROPIC_API_KEY; echo
export JARVIS_ANTHROPIC_API_KEY
docker compose -f compose.jarvis.yml --profile jarvis up -d
unset JARVIS_ANTHROPIC_API_KEY
docker compose -f compose.jarvis.yml --profile jarvis ps
curl -fsS http://127.0.0.1:8787/health
```

La chiave è disponibile al processo del container e agli amministratori Docker
tramite inspect; non viene inserita nel frontend. Reimpostarla prima di
ricreare il container. Lo stato healthy controlla soltanto HTTP (non login o
capacità AI). Senza autenticazione Claude, l'interfaccia può comunque avviarsi
ma non è garantita una risposta del modello.

Aprire http://localhost:5173 in Chrome/Edge sul server, cliccare INITIALISE,
autorizzare il microfono e provare «Hey Jarvis». Il riconoscimento browser
può inviare audio a servizi esterni; non è una soluzione vocale offline.
Italiano, risposta vocale e compatibilità mobile sono da verificare.
Per un PC remoto utilizzare eventualmente un tunnel SSH già configurato,
con inoltri solo sul loopback locale di entrambe le porte. Non aprire porte
sul router o cambiare i bind a 0.0.0.0 sull'host. Il bridge non implementa
login applicativo: Origin e Host non sono autenticazione. Il pilot è per
un host fidato, a singolo utente, non per ambienti multiutente.
Non aggiungerlo a Tailscale Serve fino all'integrazione dell'autenticazione
HTTP e WebSocket e alla verifica delle regole di rete.

### Errore EROFS di Vite

Se i log riportano `node_modules/.vite-temp` e `EROFS`, il vecchio
launcher tentava di compilare la configurazione TypeScript a runtime.
Il launcher aggiornato usa l'API preview con `configFile: false` e cache
in `/tmp` (tmpfs); il dist e' gia' costruito durante la build.
Non disattivare `read_only`. Aggiornare e ricreare solo il pilot:

```bash
git pull --ff-only
docker compose -f compose.jarvis.yml --profile jarvis up -d --build --force-recreate jarvis
docker compose -f compose.jarvis.yml --profile jarvis ps
curl -fsS http://127.0.0.1:8787/health
curl -fsS -o /dev/null -w 'Frontend HTTP %{http_code}\n' http://127.0.0.1:5173/
```

### Verifiche e arresto

```bash
docker compose -f compose.jarvis.yml --profile jarvis logs --tail=100 jarvis
docker compose -f compose.jarvis.yml --profile jarvis run --rm --no-deps jarvis npm test
docker compose -f compose.jarvis.yml --profile jarvis down
```

Non usare down -v se si vuole conservare il volume. Verificare che da LAN
le porte non siano raggiungibili, che un Origin non autorizzato sia respinto,
che non siano presenti mount o privilegi indebiti, che richieste di Bash
e di scrittura siano rifiutate e che il servizio principale resti operativo.
Docker aggiornato: versioni precedenti alla 28 hanno avuto limiti noti nel
confinamento delle porte pubblicate su loopback. Non considerare il solo
bind una garanzia sufficiente. La modalità Vite preview è per collaudo, non
il server web della futura distribuzione definitiva.

## Roadmap e criteri di accettazione

1. **Pilot**: build riproducibile, health check, test upstream, primo dialogo
   vocale, verifica risorse su Mint e isolamento. Ancora da collaudare.
2. **Accesso remoto**: frontend statico di produzione; URL bridge dinamico
   same-origin, WSS, adattamento della CSP upstream; proxy autenticato con
   sessione admin del pannello per HTTP e upgrade WS, ACL Tailscale e test
   di accesso non autorizzato. Mai pubblicare direttamente il bridge.
3. **Server MCP**: identità macchina distinta con scope minimi nel backend
   FastAPI. Prima GET stats/services/backup status e log filtrati, senza
   segreti; rete dedicata e nessun socket Docker. Nessuna password admin
   o token legacy consegnato al modello.
4. **Documenti**: cartelle di lavoro separate, permessi OS in sola lettura
   per le fonti, scrittura tramite strumenti espliciti in una cartella
   di output; PDF/DOCX/XLSX e ricerca semantica. Verificare privacy e
   consenso prima di inviare estratti a Claude.
5. **Memoria e autonomia**: SQLite per preferenze e audit, indice locale
   opzionale, scheduler separato dal WebSocket. Controlli deterministici
   prima di usare AI; limiti di frequenza, timeout, budget e circuit breaker.
   Riavvii limitati a servizi non critici e senza conflitti con Autoheal;
   notifiche ntfy/Telegram. Approvazione admin separata e verificata
   per aggiornamenti, modifiche config, cancellazioni, ripristini e reboot.

## Policy per le integrazioni

Mantenere JARVIS_ALLOW_WRITES=0: il flag upstream abilita anche Bash,
che opera con i permessi del processo. Per le azioni ammesse usare MCP
con allowlist di nomi **esatti**, argomenti e risorse verificati lato server;
la policy upstream basata anche su verbi non è un confine sufficiente.
Non delegare al prompt la decisione finale di autorizzazione. Risposte
web, file e log sono dati non fidati (prompt injection). Filtrare segreti,
validare il contenuto, registrare gli effetti e richiedere approvazioni
fuori dal controllo del modello. Non consentire a JARVIS di modificare
la propria policy, credenziali o infrastruttura di autorizzazione.

Il nuovo branch è sperimentale: nessuna modifica al deployment di produzione,
nessun merge automatico, nessuna autonomia operativa ancora attiva.
