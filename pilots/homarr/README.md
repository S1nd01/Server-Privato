# Homarr come unica home — fase isolata

Il catalogo amministrativo è generato da `SERVICES` e dalle porte HTTPS di Tailscale già previste; nessun collegamento all'interfaccia precedente. Non è un'esportazione di un'istanza live. Le schede non devono essere pubbliche. Il catalogo standard è volutamente rifiutato fino a quando accessi e ruoli siano equivalenti al pannello attuale; i link non sostituiscono l'autorizzazione dei singoli servizi.

```sh
python3 pilots/homarr/generate.py --panel-origin https://panel.example.ts.net --audience admin > manifest.json
python3 -B -m unittest discover -s pilots/homarr -v
```

Il generatore restituisce anche i servizi privi di interfaccia e le integrazioni da aggiungere. JDownloader (non parte con lo stack stock) richiede verifica della rotta effettiva; non inventare una porta. Nessuna integrazione riceve credenziali da questo file.

## Collaudo su istanza separata e privata

1. Creare un account di test e una scheda privata vuota `homeserver-pilot-*`. Creare gli App con `POST /api/apps`, annotarne gli ID veri; verificarne visibilità esclusiva amministratori (compresi catalogo e ricerca). Generare `content.json` con `board_payload.py` e gli ID reali, quindi eseguire `PUT /api/boards/{id}/content` solo sulla scheda di prova. Il payload conserva le griglie desktop e mobile.
2. Configurare Uptime Kuma, Beszel, Jellyfin, Immich (stats), Pi-hole e download con le integrazioni native supportate dalla versione installata, credenziali minime e nessun socket Docker in Homarr. Verificare che ogni ruolo veda solo dati autorizzati. Non pubblicare né modificare la protezione degli endpoint.
3. Migrare i controlli amministrativi FastAPI (utenti e grant, backup e ripristino, azioni container, modalità, log, accesso/rete). Il backend usa sessione cookie specifica; non sostituire i controlli con un token condiviso o un Docker socket in Homarr. Servono un adattatore ad accesso limitato e verifiche separate delle azioni. Prima di dismettere il frontend, provare questi controlli e i permessi negativi su copie isolate. Non usare dati reali o comandi distruttivi nelle prove.
4. Solo dopo equivalenza verificata, backup ripristinabile aggiornato e confronto risorse: un unico passaggio in produzione con rollback. Conservare backend, volumi, reti private, Tailscale senza Funnel e immagini precedenti. Nessuna pulizia del repository Restic o della libreria RomM.

La migrazione non è completata dal solo import del catalogo, né da un avvio di Homarr.

## Esito 2026-12-18 (Dell, istanza di prova)

Homarr v2.15.0 avviato solo su loopback, senza socket Docker. Import reale attraverso l'API con token di test poi revocato: 20 app con indirizzi fittizi, tutte e sei le categorie visibili nel browser, accesso anonimo a scheda e app negato (404). Il token non fa parte del repository. Ripetibile su una nuova board privata vuota usando `import_pilot.py` con `HOMARR_PILOT_TOKEN` temporaneo. Nessun servizio reale è collegato. L'indice Restic aveva un solo snapshot del 6 dicembre, `restic check --no-lock` ha superato i controlli strutturali; non è una prova di ripristino completo né un backup recente. Il frontend di produzione è rimasto Homer con 35 container del progetto attivi; non attivare alcuna migrazione prima dell'equivalenza delle autorizzazioni e dei controlli, del backup corrente e delle prove di carico.
