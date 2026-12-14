# Anteprima Homer (nessun deploy)
 
Homer è una home statica; l'autenticazione, i servizi assegnati, i controlli e i backup restano nel Pannello React/FastAPI. Il collegamento “Apri il Pannello” torna alla pagina esistente e non concede accesso. Non mettiamo nel file YAML URL diretti dei servizi, token, widget API né dati che dovrebbero dipendere dall'utente. Il file di configurazione di Homer è leggibile dal browser.

## Prova locale separata
In un checkout di prova, da Linux:
 
```sh
preview=$(mktemp -d)
printf '<title>Pannello di prova</title><p>Home di prova</p>' > "$preview/index.html"
python3 pilots/homer/prepare.py "$preview"
python3 -m http.server 18089 --bind 127.0.0.1 --directory "$preview"
```
 
Apri http://127.0.0.1:18089/homer-preview/. Il collegamento al Pannello torna alla fixture su questa porta, non al server vero. Il tool verifica SHA-256 del rilascio [Homer v26.11.4](https://github.com/homer-dashboard/homer/releases/tag/v26.11.4) e rifiuta di sovrascrivere una precedente anteprima. Non servono container aggiuntivi.
 
## Prima di un'eventuale pubblicazione
Integrare gli asset in un'immagine di prova del frontend sotto `/homer-preview/` con il Pannello ancora su `/`. Verificare regole CSP/Nginx, service worker, accessi anonimo/standard/admin, deep link del Pannello e client Android, mantenendo invariati `/api/` e la sessione. La fixture del collaudo non prova quei comportamenti in produzione. Nessuna modifica a Compose, Nginx, API, immagini o dati del Dell è inclusa.
