# Prototipo Homarr 2: catalogo del Pannello

Nessuna modifica alla produzione, alla home Homer, alle API, a Docker o a Tailscale.
Il generatore legge staticamente il catalogo FastAPI, non importa o esegue il modulo, e fallisce se anche un solo servizio manca da una categoria.

```sh
python3 pilots/homarr/generate.py --panel-origin https://panel.example.test --audience admin > homarr-admin.json
python3 pilots/homarr/generate.py --panel-origin https://panel.example.test > homarr-standard.json
python3 -m unittest discover -s pilots/homarr
```

- **Amministratori:** un Container per sezione e una tessera per servizio, inclusi i servizi opzionali, più i collegamenti a utenti, backup, accessi, rete, risorse e controlli.
- **Standard:** un solo collegamento al Pannello. Il Pannello mostra i servizi assegnati dopo login. Homarr non riceve sessioni, chiavi o regole FastAPI.
- I collegamenti sono sempre verso il Pannello, mai direttamente verso Jellyfin, Vaultwarden o porte dei servizi. Il Pannello conserva ruoli, login e azioni operative. Nessun socket Docker è necessario.

## Prima importazione di prova

Usare un Homarr **2.x separato** e una scheda **privata**, senza Internet/Funnel. Verificare che il gruppo admin possa vederla e il gruppo standard no, inclusi il catalogo App e la ricerca. Un'eventuale scheda condivisa deve usare soltanto il manifesto standard. L'endpoint di produzione deve mantenere `/pannello/` (presente nella versione Homer del Dell, non nella base GitHub del prototipo).

Il manifesto non è un backup o un file di importazione nativo Homarr. Gli oggetti in `sections[].apps[]` sono corpi per [POST /api/apps](https://homarr.dev/api-reference/apps/appRouter-create/); usarli individualmente su un'istanza vuota con un token con permesso app-create. Non rifare la creazione in blocco sulla stessa istanza: può duplicare elementi. Sostituire `/favicon.ico` con un'icona Homarr locale se necessario. Disattivare il monitoraggio delle tessere nella scheda; nessuna integrazione online è richiesta.

## Payload nativo raggruppato

Creare una nuova scheda privata con nome `homeserver-pilot-…` e senza elementi. Scaricare l'oggetto scheda tramite `board.getBoardByName`; conservare gli ID veri degli App dai risultati di `POST /api/apps` in un oggetto JSON indicizzato per `href`. Poi generare il corpo:

```sh
python3 pilots/homarr/board_payload.py --board empty-board.json --manifest homarr-admin.json --app-ids app-ids.json > content.json
```

Il generatore rifiuta schede pubbliche, con elementi o senza gli ID dei layout reali. Costruisce i Container e dispone le tessere nelle relative griglie desktop/mobile. Prima di inviare manualmente il JSON a [PUT /api/boards/{id}/content](https://homarr.dev/api-reference/boards/boardRouter-saveBoard/), rileggere la scheda (per verificare che sia ancora privata e vuota) e usare esclusivamente il suo ID. Non usare il JSON su una scheda in produzione. L'endpoint sostituisce il contenuto, non lo aggiunge.

Il payload segue [le validazioni upstream](https://github.com/homarr-labs/homarr/blob/54c4e05/packages/validation/src/shared.ts); i test coprono forme, privacy e layout con fixture, non la chiamata a un'istanza o il browser.
