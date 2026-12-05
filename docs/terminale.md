# Terminale amministratore — Tailscale SSH

La pagina Terminale del pannello è visibile agli utenti HomeServer con
ruolo admin. Contiene un collegamento fisso a Machines della console
Tailscale, non una shell incorporata. Il browser SSH deve essere aperto
dalla console Tailscale (funzione beta, disponibile su tutti i piani).
L'account Tailscale deve avere i permessi necessari per usare quella
console. Il ruolo admin HomeServer non conferisce accesso SSH; viceversa,
la policy Tailscale deve essere restrittiva anche per chi conosce il link.
Nessun endpoint di esecuzione comandi, nessun accesso nuovo al socket
Docker, nessun mount o container aggiuntivo, nessuna porta pubblicata.

## Controllo dell'host Linux

Eseguire localmente, con l'utente Linux che amministra il server,
non dentro un container e non come root:

```bash
./src/scripts/terminal-host.sh
```

Lo script è in sola lettura. Non attiva SSH e non mostra chiavi o token.
Se il client host non è attivo, installare Tailscale seguendo la guida
ufficiale per la distribuzione
(https://tailscale.com/docs/install/linux). Registrare l'host come nodo
distinto, con nome riconoscibile (es. homeserver-host), nella stessa
tailnet. Non usare i file di stato o la chiave del container. Non cambiare
l'identità del container Tailscale già usato per il pannello.
Non abilitare exit node, route o SSH nel container per questa funzione.

## Autorizzazione SSH

Prima di abilitare SSH, verificare la policy in
https://login.tailscale.com/admin/acls. La policy è condivisa da tutta
la tailnet; salvare una copia e modificare solo le regole necessarie.
Consentire TCP 22 verso l'host Linux e SSH solo al proprio account
Tailscale, come utente Linux amministratore non root. Usare check mode
con ri-autenticazione a ogni sessione. Non usare root, wildcard,
autogroup:nonroot per un host condiviso o regole generiche che consentano
ad altri membri l'accesso. Verificare anche i grant/ACL e le regole SSH
già presenti: sono additive, una regola più restrittiva non revoca
automaticamente quelle più larghe.

Esempio di frammenti da adattare alla policy reale, **non un file da
sostituire integralmente**. Sostituire l'account di esempio con il
proprio account Tailscale; sostituire l'utente Linux se diverso.
Il tag deve essere assegnato soltanto al nodo host Linux, non al container.
Prima di assegnarlo controllare l'impatto delle regole basate sul
proprietario: un nodo tagged non è più user-owned.

```json
{
  "tagOwners": {
    "tag:homeserver-host": ["admin@example.com"]
  },
  "grants": [
    {
      "src": ["admin@example.com"],
      "dst": ["tag:homeserver-host"],
      "ip": ["tcp:22"]
    }
  ],
  "ssh": [
    {
      "action": "check",
      "checkPeriod": "always",
      "src": ["admin@example.com"],
      "dst": ["tag:homeserver-host"],
      "users": ["mattia"]
    }
  ]
}
```

Verificare il risultato nell'editor della policy e con un altro account
non autorizzato (l'accesso SSH deve fallire). Non modificare le regole
che mantengono l'accesso ai servizi esistenti senza verificarle.
Riferimenti:
https://tailscale.com/docs/features/tailscale-ssh
https://tailscale.com/docs/reference/syntax/policy-file

## Attivazione manuale

Soltanto dopo avere verificato la policy e il nodo host, da terminale
locale:

```bash
sudo tailscale set --ssh
```

Tailscale SSH gestisce SSH in ingresso dalla tailnet, non richiede
OpenSSH attivo. Eventuali servizi OpenSSH già esposti su LAN o altre
interfacce rimangono separati e devono essere verificati.
Non aprire porte sul router e non abilitare Funnel. Non disattivare
l'accesso locale o un accesso di emergenza già funzionante.

Aprire HomeServer > Terminale > Apri console SSH Tailscale, oppure
https://login.tailscale.com/admin/machines. Individuare il nome DNS/IP
host riportato dallo script, scegliere SSH e accedere come utente Linux
autorizzato. La sessione SSH è esterna al pannello, non usa la password
del pannello e non si chiude con il logout dal pannello.

## Collaudo

```bash
whoami
hostname
docker ps
python3 --version
sensors
```

Il nome host e l'utente devono corrispondere al Dell. Verificare che un
utente standard non veda la pagina Terminale anche con accesso diretto
a #/terminal, e che un utente Tailscale non autorizzato non possa
aprire una sessione SSH al nodo. Il gruppo docker è sostanzialmente
equivalente a root: non concederlo ad altri utenti per questa funzione.
Non eseguire comandi che aggirano il ciclo di vita Core (up globale,
down -v, rimozioni durante un backup). Uscire con exit.
Per revocare Tailscale SSH sull'host, da terminale locale:
```bash
sudo tailscale set --ssh=false
```
Revocare anche le regole di accesso non più necessarie. Il test di accesso
reale richiede il nodo e la policy del proprietario, non è simulato in CI.
