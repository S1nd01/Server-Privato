#!/usr/bin/env python3
"""Generate a private Homarr catalogue; no network or credentials."""
import argparse
import ast
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
GROUPS = {
    "Sicurezza e rete": ["vaultwarden", "pihole", "tailscale"],
    "Foto": ["immich", "immich-ml"],
    "Streaming e giochi": ["jellyfin", "plex", "romm", "seerr", "maintainerr", "download"],
    "File e conversione": ["scambio", "syncthing", "compressione", "convertx"],
    "Monitoraggio e notifiche": ["uptime-kuma", "ntfy", "beszel", "telegram"],
    "Amministrazione": ["portainer", "manutenzione"],
}
PANEL = [
    ("Pannello e servizi assegnati", "", "Login, servizi e funzioni disponibili per il tuo ruolo"),
    ("Utenti", "users", "Gestisci utenti e servizi assegnati"),
    ("Controlli", "controls", "Controlli operativi e log"),
    ("Backup", "backup", "Backup e ripristino"),
    ("Rete", "network", "Stato della rete"),
    ("Accessi", "access", "Informazioni sugli accessi"),
    ("Risorse", "resources", "Dashboard amministratore"),
]

def catalog(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    assign = next(n for n in tree.body if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == "SERVICES" for t in n.targets))
    return ast.literal_eval(assign.value)

def generate(origin, services, audience):
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment
            or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]+)?", parsed.netloc)):
        raise ValueError("Specificare solo l'origine HTTPS del Pannello, senza percorso o credenziali")
    base = f"https://{parsed.netloc}"
    ids = [sid for group in GROUPS.values() for sid in group]
    if len(ids) != len(set(ids)) or set(ids) != set(services):
        raise ValueError(f"Catalogo non allineato: mancanti={set(services)-set(ids)}; obsoleti={set(ids)-set(services)}")
    def app(name, href, description):
        if not 1 <= len(name) <= 64:
            raise ValueError(f"Nome Homarr non valido: {name}")
        return {"name": name, "description": description, "iconUrl": "/favicon.ico",
                "href": href, "pingUrl": ""}
    panel = [app(name, base + "/pannello/" + ("#/" + path if path else ""), desc)
             for name, path, desc in (PANEL if audience == "admin" else PANEL[:1])]
    sections = [{"title": "Pannello", "apps": panel}]
    if audience == "admin":
        for name, ids in GROUPS.items():
            cards = []
            for sid in ids:
                if not re.fullmatch(r"[a-z0-9-]+", sid):
                    raise ValueError("ID del servizio non valido")
                entry = services[sid]
                cards.append(app(entry["name"], base + "/pannello/#/services/" + sid,
                                 entry.get("description")))
            sections.append({"title": name, "apps": cards})
    return {"audience": audience, "sections": sections}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel-origin", required=True)
    parser.add_argument("--audience", choices=["admin", "standard"], default="standard")
    args = parser.parse_args()
    print(json.dumps(generate(args.panel_origin, catalog(ROOT / "src/backend/app/services.py"),
                              args.audience), ensure_ascii=False, indent=2))
