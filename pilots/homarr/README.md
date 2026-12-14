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

Nell'editor Homarr creare un [Container](https://homarr.dev/docs/management/boards/) per `sections[].title` e inserire le app della relativa lista. Non eseguire `PUT /api/boards/{id}/content` su una scheda esistente: sostituisce le sezioni e gli elementi omessi e richiede il payload dell'editor e gli ID effettivi. La convalida qui riguarda copertura e destinazioni, non l'importazione in Homarr o il browser.
