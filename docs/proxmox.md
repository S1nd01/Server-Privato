# Proxmox VE — migrazione progressiva (fase 5)

Questa modalità è facoltativa. Il Compose di base continua a funzionare come prima.
Il branch prepara l'infrastruttura, non installa Proxmox sull'host esistente.
**Non formattare il disco del server prima di aver verificato una copia indipendente
di tutti i dati e un ripristino funzionante.** Proxmox VE ufficiale richiede x86_64,
KVM richiede virtualizzazione hardware; un Raspberry Pi ARM non è un target
supportato da questa procedura.

## Architettura

- VM 100 homeserver: Debian amd64 o Ubuntu Server, Docker Compose, servizi
  e Tailscale Serve attuale. Conserva gli indirizzi HTTPS e la segregazione Docker.
- LXC 101 hs-dns: Debian non privilegiato, AdGuard Home nativo e Unbound locale.
- LXC 102 hs-access: Debian non privilegiato, accesso amministrativo indipendente
  dalla VM attraverso Tailscale, da configurare dopo le ACL.
- Proxmox VE: gestione guest, storage, firewall, snapshot e vzdump.
- Restic resta per i dati applicativi. Portainer resta opzionale.
- Il pannello React/FastAPI rimane locale durante la migrazione: il backup manuale,
  le modalità operative e i ruoli applicativi non sono equivalenti in Proxmox.

Un solo host resta un singolo punto di guasto. DNS e accesso indipendenti dalla
VM non significano indipendenti dal server fisico.

## 1. Inventario e preparazione

Sul Linux attuale (non richiede root):

```bash
python3 infra/proxmox/inventory.py
```

Conservare il risultato; non è una verifica completa di IOMMU o passthrough.
Prima della migrazione registrare i dati effettivi, UID/GID, dischi e filesystem,
IP DHCP/statici, VLAN, porte, Compose file e profili, immagini in uso. Verificare
gli snapshot Restic e un backup offline a servizi fermi di tutto DATA_DIR,
inclusi media, foto, ROM, sync, scambio e database esclusi da Restic. Considerare
i filesystem montati sotto DATA_DIR separatamente. Conservare .env, chiavi
WireGuard, passphrase, eventuali bind esterni e configurazione di rclone fuori
dall'host, cifrati. Non pubblicarli su GitHub.

Se possibile installare Proxmox su un disco/host separato, mantenendo intatto il
disco precedente. Disconnettere i dischi dati durante l'installazione se possibile.
Usare console fisica, rete cablata, IP di management riservato e accesso HTTPS
su porta 8006 solo dalla rete amministrativa. Non inoltrarla su Internet.
Verificare le fonti e il checksum dell'ISO ufficiale; installazione manuale:
https://www.proxmox.com/en/products/proxmox-virtual-environment/get-started

## 2. Creazione guest

Sul nodo Proxmox già installato copiare la directory infra/proxmox (non .env).
Scaricare un ISO Debian amd64 verificato e il template Debian amd64 tramite
la GUI, su uno storage con contenuti ISO/vztmpl. Verificare lo storage immagini
VM e rootdir LXC (local-lvm è solo un esempio), bridge e capacità libera.

```bash
cp infra/proxmox/guests.example.json /root/guests.json
chmod 600 /root/guests.json
nano /root/guests.json
python3 infra/proxmox/provision.py /root/guests.json
```

Sostituire tutti i placeholder ISO/template e gli IP documentali 192.0.2.x.
Usare IP LAN liberi riservati, non quelli del server originale. Verificare
assenza conflitti, subnet e gateway. I VMID 100/101/102 e risorse sono esempi,
non scelte definitive. Le risorse di esempio sono 10 GiB VM, 1 GiB DNS,
512 MiB accesso più riserva host; non dimensionano i dati o ZFS.

La simulazione funziona anche senza Proxmox. Dopo aver verificato il piano,
eseguire **uno alla volta** sul nodo, come root:

```bash
python3 infra/proxmox/provision.py /root/guests.json --guest homeserver --apply --confirm-vmid 100
python3 infra/proxmox/provision.py /root/guests.json --guest dns --apply --confirm-vmid 101
python3 infra/proxmox/provision.py /root/guests.json --guest access --apply --confirm-vmid 102
```

Adattare gli ID ai valori configurati. Lo script controlla architettura, bridge,
media, storage, VMID e RAM fisica; non riserva capacità, non verifica conflitti IP
e non sostituisce la verifica dei limiti dello storage o degli altri guest.
Non avvia nulla e non sovrascrive guest. Se create fallisce, esaminare la GUI
prima di riprovare: potrebbero esserci risorse parziali. Nessuna cancellazione automatica.

## 3. Migrazione Docker nella VM

Avviare VM 100 dalla GUI, installare il sistema operativo e poi qemu-guest-agent
e Docker Engine/Compose dai repository ufficiali. Rimuovere l'ISO virtuale
dopo l'installazione e impostare boot scsi0. Non installare Docker sul nodo PVE.
Installare python3, iproute2, rsync nella VM. Usare disco dati ext4/xfs con
capacità sufficiente e mount persistente; la dimensione del disco OS in esempio
non è destinata all'intera libreria. Allineare UID/GID al server originale.

Clonare repository e branch nella VM, trasferire .env e file segreti tramite
canale sicuro. Prima di lanciare sync-env.sh correggere percorsi assoluti
DATA_DIR, RESTIC_REPO_DIR, BACKUP_DISK_DIR, BACKUP_MOUNT_PARENT, BACKUP_DIR,
RESTIC_PASSWORD_FILE, BACKUP_PASSPHRASE_FILE, eventuale WIREGUARD_KEY_FILE,
PUID/PGID, IP di bind e COMPOSE_FILE. Verificare l'accesso al disco esterno
dalla VM (passthrough USB o storage dedicato, mai montato RW da entrambi).
Per la copia dati finale fermare il Compose originale in una finestra di
manutenzione; usare rsync in modalità archivio con preservazione ID numerici,
ACL e xattr verso il filesystem nuovo, senza --delete. Prima usare --dry-run,
controllare i mount annidati e verificare la copia finale. Non avviare database
su dati copiati a caldo. Non avviare in parallelo identità Tailscale/Syncthing,
notifiche o downloader duplicati. In laboratorio usare dati e identità di prova.

```bash
python3 infra/proxmox/guest-preflight.py --require-kvm-guest
python3 src/scripts/check-config.py
docker compose config --quiet
```

Il preflight legge il Compose effettivo, verifica file/permessi dei segreti,
bind mount e indirizzi della VM, senza stampare valori del .env. Non avvia
servizi. Se il disco Restic è removibile collegarlo per la verifica; scollegarlo
in sicurezza dopo i test. Correggere ogni errore prima dell'avvio.
Usare le immagini compatibili con le versioni originali (checkpoint fase 4
quando integrata), non aggiornare insieme alla migrazione. Ricreare i servizi
con i medesimi profili e file Compose, poi riapplicare lo stato voluto.
Controllare login Vaultwarden, import/foto Immich, Jellyfin, VPN, accessi
Tailscale, Restic, ntfy e Syncthing. Ripetere i test dei branch precedenti.
GPU passthrough soltanto dopo aver verificato CPU, IOMMU, gruppo PCI e
supporto driver nella VM; non attivato automaticamente.

## 4. DNS in LXC 101

Avviare il LXC dalla GUI; amministrarlo via pct enter (nessuna porta SSH
necessaria). Installare unbound, dnsutils e ca-certificates dai repository
Debian, copiare unbound-lxc.conf in /etc/unbound/unbound.conf.d/homeserver.conf.
Non sostituire i file trust anchor del pacchetto. Controllare:

```bash
unbound-checkconf
systemctl restart unbound
dig @127.0.0.1 -p 5335 example.com
dig @127.0.0.1 -p 5335 dnssec-failed.org
```

Il secondo deve dare SERVFAIL se DNSSEC è effettivamente operativo.
Installare AdGuard Home nativo dalla release ufficiale verificando checksum:
https://github.com/AdguardTeam/AdGuardHome/releases
La versione testata in Docker nella fase 2 è v1.0.1; il binario nativo e la
configurazione LXC vanno collaudati separatamente. Non abilitare DHCP.
Configurare interfaccia admin accessibile solo da rete amministrativa, DNS
TCP/UDP 53 sull'IP del LXC, upstream unico 127.0.0.1:5335 e nessun fallback
pubblico. Applicare le regole della fase 2 e testare query consentite/bloccate
prima di aggiornare il router. Proxmox firewall: DNS solo dai client LAN e
tailnet autorizzati, admin solo dagli amministratori, Unbound non pubblicato.
Mantenere Pi-hole e vecchio DNS durante il collaudo; dopo il cutover non usare
due filtri con policy divergenti come primario/secondario. Aggiornare le route
DNS Tailscale e i nameserver solo dopo i test. Prima di spegnere Pi-hole/Unbound
nella VM, verificare che nessun client dipenda dal vecchio IP e che il pannello
non li riattivi. La migrazione AdGuard dei volumi della fase 2 è separata:
esportare work/conf e validare la compatibilità, senza copiarli su un'istanza attiva.

## 5. Accesso amministrativo LXC 102

Mantenere Tailscale Serve dentro la VM Docker: usa nomi DNS interni dei container
non risolvibili dal LXC. Il nuovo LXC è dedicato all'accesso a Proxmox e DNS,
non sostituisce automaticamente il reverse proxy. Creare nuova identità,
non copiare lo stato di Tailscale del vecchio nodo. In Proxmox, aggiungere
solo /dev/net/tun tramite Resources > Add > Device Passthrough; lasciare LXC
non privilegiato. Installare Tailscale dal repository ufficiale e configurare
--accept-dns=false per evitare una dipendenza circolare. Abilitare IP forwarding
seguendo le istruzioni ufficiali per subnet router, pubblicare solo route /32
degli IP privati strettamente necessari e approvarle nella console Tailscale.
Non pubblicare tutta la LAN per default, non usare Funnel.
Prima di approvare le route definire grants/ACL admin-only per management
8006 e SSH, DNS TCP/UDP 53 per client autorizzati e nessun accesso alle altre
porte amministrative. Verificare da account non admin e account admin;
mantenere console locale disponibile durante ogni cambio rete.
https://tailscale.com/docs/features/containers/lxc/lxc-unprivileged
https://tailscale.com/kb/1019/subnets

## 6. Passaggio amministrativo facoltativo

Quando la VM e l'accesso PVE funzionano, aggiungere compose.proxmox.yml in coda
a COMPOSE_FILE (mantenere base, override e VPN, se in uso). Esempio base:

```bash
# .env: COMPOSE_FILE=compose.yaml:compose.override.yml:compose.proxmox.yml
docker compose config --quiet
docker compose up -d backend tailscale
```

L'override disattiva il reboot host dal pannello e rimuove soltanto la route
HTTPS 443 del pannello legacy da Tailscale Serve; i servizi applicativi e gli
altri proxy restano invariati. Accesso al pannello locale via 127.0.0.1:8088
(HTTPS/cookie Secure tramite localhost secondo browser; se non funziona
riabilitare il percorso HTTPS legacy per completare backup e collaudo).
Per l'accesso da PC amministrativo usare tunnel SSH quando disponibile.
Verificare tailscale serve status dopo la ricreazione: la route 443 non deve
essere presente. Non esporre Portainer o API PVE su WAN; Portainer ha accesso
al socket Docker e va riservato agli amministratori.
Non fermare definitivamente frontend/backend/docker-gate finché Restic,
controlli e accessi standard non sono sostituiti. Per rollback dell'override,
rimuovere solo compose.proxmox.yml da COMPOSE_FILE e ricreare backend/tailscale.
Verificare il ripristino della route 443.

## 7. Backup e avvio

Proxmox vzdump su storage separato dal nodo, preferibilmente PBS su altra
macchina; verificare backup e restore di VM/LXC. Snapshot VM non sostituiscono
backup indipendenti e non garantiscono consistenza dei database. I dischi
passthrough e mount esterni possono non essere inclusi, verificare copertura.
Mantenere Restic, backup Vaultwarden e dump Immich, più copia delle nuove
configurazioni DNS e accesso (cifrata). Conservare passphrase fuori dal nodo.
Solo dopo il collaudo abilitare onboot nella GUI con priorità DNS/accesso
prima della VM; definire tempi di startup adeguati e testare riavvio.
Per rollback completo: arrestare i nuovi guest prima di riaccendere il server
originale, ripristinare router/DNS/route e verificare dati aggiornati intervenuti
dopo il cutover; non sovrascrivere in automatico. Se si sono verificati nuovi
scritti, concordare una procedura di riconciliazione prima del ritorno.

## Verifiche e limiti

CI: validazione piano, preflight con dati sintetici e Compose overlay.
Non esegue qm/pct su un nodo reale, non installa PVE, non prova GPU,
LXC o reti reali. Nessuna modifica all'host, nessun cambio IP, nessuna
rimozione dei container esistenti. La convergenza con le fasi 1–4 resta separata.
