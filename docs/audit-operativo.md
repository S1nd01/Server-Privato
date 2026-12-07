# Verifica dopo l'hardening

Prima di usare il ramo security in produzione, eseguire i test di GitHub Actions e un backup verificato. Le regole Tailscale e il router sono esterni al repository: non applicare regole cieche che potrebbero interrompere l'accesso remoto.

## Audit dell'host

```bash
./src/scripts/audit-sicurezza.sh
# opzionale, dopo installazione verificata di Trivy:
./src/scripts/audit-sicurezza.sh --images
```

Lo script non cambia configurazioni e non stampa i valori delle variabili d'ambiente. L'output contiene comunque topologia, nomi, indirizzi e regole firewall: conservarlo privatamente. Per vedere tutte le regole firewall eseguire localmente anche con privilegi amministrativi. Verificare che non vi siano porte amministrative esposte sulla LAN, forwarding WAN, UPnP o Funnel. In Docker precedente a 28.0.0, il binding a localhost non è una garanzia sufficiente contro altri host dello stesso segmento: aggiornare e verificare da un client LAN.

Per un controllo Linux più completo, eseguire Lynis (da una fonte verificata). Trivy esamina gli ID delle immagini realmente in esecuzione; un aggiornamento di un tag non aggiorna un container già avviato. Consultare gli advisory del produttore e verificare la versione corretta prima di aggiornare immagini o tool. Non sono eseguiti exploit o scansioni di altri host.

## Accessi Tailscale

Nella console Tailscale verificare la policy Grants: nessuna regola globale allow-all; concedere agli utenti standard soltanto le porte dei servizi loro assegnati. Riservare 443 (pannello, con login), 8053, 7878, 8989, 9696, 8080, 9443, 6767, 3001, 8888, 8090, 6246 e 8384 agli amministratori dove opportuno. Limitare anche i subnet routes e abilitare MFA sul provider di identità, approvazione dispositivi e revoca delle chiavi inutilizzate. Non attivare Funnel. Verificare sempre da un dispositivo amministrativo e da un dispositivo standard.

## Dati e backup

Mantenere almeno sette snapshot e una copia indipendente offline/immutabile, con retention dimensionata alla capacità del disco. La CI verifica dati di prova, non i backup personali. Effettuare un ripristino effettivo in una directory separata prima di dichiarare sicuro il backup. Impostare esplicitamente VW_SIGNUPS=false dopo la creazione dell'account e abilitare 2FA in Vaultwarden. Proteggere .env e le passphrase; non committarli.

## Supply chain

Il workflow Audit dipendenze esegue pip-audit e npm audit; i risultati sono distinti dai test funzionali. Dependabot è predisposto, ma il file deve raggiungere il branch predefinito e le funzionalità GitHub devono essere abilitate. Lo script locale permette scansioni immagini senza installare automaticamente scanner o aggiornare servizi. Una segnalazione CVE richiede triage e correzione, non è prova di sfruttabilità.
