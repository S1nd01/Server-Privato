# Homarr: candidato isolato, non distribuibile

Il candidato non modifica Compose, i proxy o gli account in produzione. La prova
usa il binario Homarr ufficiale 2.16.0 fissato a digest, solo con HTTP loopback
dietro un reverse proxy HTTPS sulla stessa macchina CI. I due hostname di test
sono sintetici e distinti ma sullo stesso sito. Il database FastAPI, le utenze e
gli effetti (backup, riavvio) sono sintetici.

## Catalogo e autorizzazioni

- Admin: categorie native e schede testuali derivate dal catalogo FastAPI in una
  board privata. Vaultwarden precede Pi-hole in Security; RomM è escluso.
  Nessun indirizzo di produzione, voce nell'App registry globale, redirect al
  vecchio pannello, Docker socket o credenziale condivisa. IT-Tools, Excalidraw
  e Vikunja restano fuori finché le rispettive verifiche sono concluse.
- Standard: solo widget browser dei servizi assegnati, senza controlli admin né
  accesso alla board admin. I controlli FastAPI verificano il ruolo anche
  quando la richiesta HTTP è inviata direttamente.
- Non importare informazioni riservate attraverso `app.create`: nella versione
  fissata, `app.selectable` restituisce le app globali a qualsiasi utente
  autenticato; `app.byId` permette di leggerle anche se compaiono solo su board
  private. La privacy della board non si estende alle app globali.

## Gate bloccanti

1. Il digest esatto del runtime deve passare Trivy senza vulnerabilità HIGH o
   CRITICAL. Le prove Debian e rebuild sorgente sono solo CI; nessuna immagine
   risultante viene pubblicata. Verificare anche la provenienza e rieseguire
   Chromium sullo stesso artefatto che si intende distribuire.
2. Non esporre un'origine alternativa: ingressi HTTPS separati ma same-site,
   accesso solo tailnet, nessuna porta pubblica LAN/Funnel, nessun accesso al
   backend che aggiri il proxy. Consenti il framing dell'unica UI compatta
   da un'allowlist esplicita, mantenendo deny sul pannello completo e
   bloccando le mutazioni fuori origine. Conservare il cookie host-only,
   Secure, HttpOnly e SameSite=Strict; porte diverse sullo stesso hostname
   non isolano cookie.
3. Identità: le due sessioni del prototipo sono indipendenti. Testare con ruoli
   reali di staging e casi di disallineamento; per un login unico, legare
   Homarr e FastAPI allo stesso soggetto/ruoli autorevoli, senza trasferire
   sessioni con header condivisi. In alternativa richiedere login admin FastAPI
   esplicito, non offrire controlli admin agli utenti standard dal dashboard e
   verificare revoca/logout indipendenti. Mai far agire una sessione standard
   con una credenziale applicativa admin.
4. Le schede native di prova riportano nomi/categorie, non costituiscono
   launcher live né copertura completa per backup/restore, gestione utenti,
   controlli o monitoraggio. Prima di ritirare Homer testare in staging tutti
   questi flussi, ogni servizio contro i rispettivi grant, e il rollback.
5. Il vecchio frontend resta la home finché i gate sono verdi e l'utente
   autorizza il passaggio. Nessun pull/deploy sul Dell da questo ramo.
