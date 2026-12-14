# Pilota Authelia (non produzione)

Da una macchina di sviluppo o CI con Docker Compose, Curl e OpenSSL:
```bash
bash pilot/authelia/smoke.sh
```

La porta HTTPS 18443 è esposta solo sul loopback; il test usa risoluzione locale
e il certificato effimero come CA di test. Non configura DNS, Tailscale, Docker
dello stack attivo o un utente reale. La fixture HTTP ascolta solo sul loopback
interno del container Nginx; Authelia non è pubblicata. Credenziali e chiavi
casuali vengono generate e cancellate dal test. Nessun permesso del Pannello
è sostituito. Le credenziali/host della prova non costituiscono configurazione di produzione.

Prima di collegare un'app reale, serve rimuovere o restringere il suo URL diretto,
verificare login e client nativi, definire utenti/gruppi, TLS reale e recupero
di accesso. Il test copre una sola regola a un fattore, non MFA, OIDC o accesso remoto.

Riferimento: [Authelia / Nginx](https://www.authelia.com/integration/proxies/nginx/).
