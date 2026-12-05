#!/usr/bin/env bash
# Read-only local host prerequisites for Tailscale SSH. Never enables SSH,
# installs packages, changes routes, modifies ACLs or prints auth keys.
set -euo pipefail
if [ "$#" -ne 0 ]; then
  echo "Uso: ./src/scripts/terminal-host.sh (sola lettura)" >&2
  exit 2
fi
printf 'Host Linux: %s\nUtente: %s\n' "$(hostname)" "$(id -un)"
if [ "$(id -u)" -eq 0 ]; then
  echo "AVVISO: esegui dal tuo account Linux non root per verificare i tuoi permessi."
fi
if command -v python3 >/dev/null 2>&1; then
  python3 --version
else
  echo "Python 3: non trovato"
fi
if command -v docker >/dev/null 2>&1; then
  if docker info --format '{{.ServerVersion}}' >/dev/null 2>&1; then
    echo "Docker: accessibile dall'utente corrente"
    docker compose version || true
  else
    echo "Docker: daemon non accessibile dall'utente corrente"
  fi
else
  echo "Docker: non trovato"
fi
if systemctl is-active --quiet ssh; then
  echo "OpenSSH: attivo (indipendente da Tailscale SSH)"
else
  echo "OpenSSH: non attivo (non obbligatorio per Tailscale SSH)"
fi
if ! command -v tailscale >/dev/null 2>&1 || ! systemctl is-active --quiet tailscaled; then
  echo "Tailscale host: client/daemon non disponibile o inattivo. Il container da solo non basta."
  exit 1
fi
echo "Tailscale host: daemon attivo"
if ! command -v python3 >/dev/null 2>&1; then
  echo "Impossibile verificare lo stato strutturato senza Python 3."
  exit 1
fi
# Do not display raw JSON (AuthURL, peer identities, other metadata).
tailscale status --json | python3 -c '
import json, sys
try:
    state = json.load(sys.stdin)
    me = state.get("Self") or {}
    print("Stato Tailscale host:", state.get("BackendState", "Unknown"))
    print("Nome DNS host:", (me.get("DNSName") or "non disponibile").rstrip("."))
    print("IP Tailscale host:", ", ".join(me.get("TailscaleIPs") or state.get("TailscaleIPs") or []) or "non disponibile")
    if state.get("BackendState") != "Running" or not me.get("TailscaleIPs"):
        sys.exit(1)
except (ValueError, TypeError, AttributeError):
    print("Stato Tailscale host non interpretabile.", file=sys.stderr)
    sys.exit(1)
'
echo "Controllo preliminare completato. SSH e ACL non verificati."
echo "Confronta il nome/IP con il nodo container nella pagina Machines prima di abilitare SSH."
