#!/usr/bin/env python3
"""Compare the Compose service catalog with the paired pilot. No writes or deploys."""
import argparse
import json
import sys

VALIDATED = {
    "backend": "host (API limitata al pilota)",
    "frontend": "host",
    "jellyfin": "host",
    "ntfy": "host",
    "syncthing": "host (GUI, non sincronizzazione fra dispositivi)",
    "tailscale": "host (demone offline, HTTPS su tailnet non collaudato)",
    "pihole": "dns",
    "unbound": "dns",
}

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--require-complete", action="store_true")
args = parser.parse_args()
try:
    services = json.load(sys.stdin)["services"]
except (ValueError, KeyError, TypeError):
    parser.error("Passa su stdin il risultato di docker compose config --format json")
if not isinstance(services, dict) or not services:
    parser.error("L'inventario servizi è vuoto")
present = sorted(services.keys() & VALIDATED.keys())
missing = sorted(services.keys() - VALIDATED.keys())
print(f"Implementati nel pilota: {len(present)}/{len(services)}")
for name in present:
    print(f"  {name}: {VALIDATED[name]}")
print(f"Non trasferiti: {len(missing)}")
for name in missing:
    profile = services[name].get("profiles", [])
    print(f"  {name}" + (f" (profili: {', '.join(profile)})" if profile else ""))
if args.require_complete and (missing or any("(" in VALIDATED[key] for key in present)):
    print("Non pronto per sostituire la produzione: verificare parità funzionale e ripristino.", file=sys.stderr)
    sys.exit(1)
