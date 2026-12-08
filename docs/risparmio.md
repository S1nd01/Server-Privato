# Modalità operative (API legacy)

Nella dashboard v2 i pulsanti Risparmio e Normale sono stati rimossi. I servizi rimangono controllabili uno per uno dalle schede.

Le modalità sono ancora definite in `MODES` in `src/backend/app/services.py` per compatibilità con eventuali client API esistenti: `GET /api/modes` le elenca e `POST /api/modes/{id}/apply` le applica. Restano riservate all'amministratore. Tailscale non viene fermato da queste azioni.
