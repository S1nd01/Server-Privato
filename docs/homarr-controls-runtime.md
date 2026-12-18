# Runtime dei controlli Homarr (staging, non distribuire)

Il widget usa la board privata nativa Homarr e il backend FastAPI esistente. Non carica il vecchio frontend, non importa App globali, non contiene URL dei servizi né statistiche simulate. Le tessere mostrano solo le righe autorizzate di GET /api/services; l'apertura diretta è disabilitata fino al collaudo di un launcher con controllo dell'ingresso effettivo dei servizi. RomM non viene proposta come tessera, comando o nuovo permesso; il widget non cancella i dati. Il layout compatto e i colori già approvati rimangono invariati.

## Contratto di integrazione

- Il backend serve soltanto `/controls/`, `/controls/widget.css`, `/controls/runtime.js`, `/controls/management.js`, `/controls/metrics.js`. Il mount è disabilitato per default. Configurare in staging `HOMARR_CONTROLS_ORIGIN` e `HOMARR_CONTROLS_WIDGET_ORIGIN` come due origini HTTPS canoniche distinte, senza slash finale. Conservare Host esatto nel proxy. Il CSP ammette soltanto la prima origine come antenato e, oltre al backend same-origin, come destinazione del browser.
- Aggiungere un solo iframe privato Homarr puntato all'URL di staging `/controls/`, con scroll e le opzioni sandbox verificate. Non aggiungere link/credenziali al registro App; non esporre porte Docker/API dirette.
- Login/logout/sessione usano i tre handler FastAPI nativi (`GET /api/session`, `POST /api/session/login` e `POST /api/session/logout`), con cookie HttpOnly e header di scrittura esistente. Nessun token d'amministrazione condiviso.
- Ogni altra chiamata richiede una prova nuova da `POST https://<homarr>/__launch/proof`, JSON `{method,target}`, con credenziali Homarr e CORS esatto del widget. Inoltra `X-Homarr-Proof` sulla stessa coppia metodo/path/query; le scritture aggiungono `X-HomeServer-Request: 1`. Il runtime si chiude senza dati quando la prova manca o non è accettata. Non usare il broker di test in staging/produzione.
- Il backup conservativo è disponibile solo se lo stato autenticato annuncia `capabilities.preserve_existing === true`; invia esplicitamente `{kind:"backup",preserve_existing:true}`. Non ci sono operazioni di forget/prune. Il riavvio richiede la password nativa ed è mostrato solo se il backend lo abilita.

## Collaudi e confini

Test degli asset, CSP, default-off e contratti FastAPI con DB account temporaneo e Docker mock. Test Chromium con Homarr reale e asset/handler FastAPI effettivi, broker di test isolato e Docker mock. Le prove non verificano l'autorizzazione del gateway produttivo, TLS/CORS e ingressi del Dell, backup/restore/reboot reali, PWA o il collegamento delle app. L'eventuale promozione richiede collaudo con il middleware d'identità separato e rollback; nessuna modifica ai gate.
