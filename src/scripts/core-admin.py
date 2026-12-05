#!/usr/bin/env python3
"""Amministrazione locale del Core, senza estendere il Docker Gate.

Comandi in anteprima per default; --apply esegue. Non è un endpoint web.
Usa il Compose e il .env esistenti, incluse le eventuali sovrapposizioni VPN.
"""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/backend"))
from app.core.registry import MODULES, MANAGED_NAMES, RETIRED_NAMES  # noqa: E402

COMPOSE = ["docker", "compose", "--profile", "*"]
ESSENTIAL = ("docker-gate", "backend", "frontend", "tailscale", "unbound", "pihole", "ntfy")
INACTIVE = {"created", "exited"}


def run(args, capture=False):
    if capture:
        # config/inspect possono contenere segreti; mai mostrarne stdout/stderr.
        result = subprocess.run(args, cwd=ROOT, text=True, capture_output=True)
        if result.returncode:
            raise RuntimeError(f"Comando di inventario non riuscito: {shlex.join(args[:4])}")
        return result.stdout
    subprocess.run(args, cwd=ROOT, check=True)


def config():
    result = json.loads(run(COMPOSE + ["config", "--format", "json"], capture=True))
    if result.get("name") != "homeserver":
        raise RuntimeError("Il progetto Compose deve chiamarsi homeserver.")
    return result


def by_name(cfg):
    services = cfg["services"]
    result = {}
    for key, spec in services.items():
        name = spec.get("container_name", key)
        if name in result:
            raise RuntimeError("Nome container duplicato nel Compose.")
        result[name] = key
    return result


def validate_closure(cfg, selected):
    """Nessuna dipendenza implicita fuori dal gruppo richiesto."""
    for key in selected:
        spec = cfg["services"][key]
        deps = set(spec.get("depends_on") or {})
        for field in ("network_mode", "ipc", "pid"):
            value = str(spec.get(field) or "")
            if value.startswith("service:"):
                deps.add(value.split(":", 1)[1])
            elif value.startswith("container:"):
                raise RuntimeError(f"{key}: dipendenza da container esterno non ammessa.")
        if spec.get("links") or spec.get("volumes_from"):
            raise RuntimeError(f"{key}: dipendenze implicite non gestite.")
        if not deps <= set(selected):
            raise RuntimeError(f"{key}: dipendenza fuori dal gruppo: {', '.join(sorted(deps - set(selected)))}")
        if spec.get("scale", 1) != 1 or (spec.get("deploy") or {}).get("replicas", 1) != 1:
            raise RuntimeError(f"{key}: repliche multiple non supportate.")


def module_services(cfg, module_id):
    m = MODULES[module_id]
    names = by_name(cfg)
    missing = set(m.containers) - m.optional - names.keys()
    if missing:
        raise RuntimeError("Container mancanti nella configurazione: " + ", ".join(sorted(missing)))
    selected = [names[n] for n in m.containers if n in names]
    validate_closure(cfg, selected)
    return selected


def essential_services(cfg):
    missing = set(ESSENTIAL) - cfg["services"].keys()
    if missing:
        raise RuntimeError("Servizi essenziali mancanti: " + ", ".join(sorted(missing)))
    if any((cfg["services"][k].get("container_name") or k) in MANAGED_NAMES for k in ESSENTIAL):
        raise RuntimeError("Un servizio essenziale non può appartenere a un modulo esclusivo.")
    validate_closure(cfg, ESSENTIAL)
    return list(ESSENTIAL)


def inspect_known(cfg, names):
    names = set(names)
    existing = set(run(["docker", "ps", "-a", "--format", "{{.Names}}"], capture=True).splitlines())
    mapping = by_name(cfg)
    rows = {}
    for name in sorted(existing & names):
        data = json.loads(run(["docker", "inspect", "--type", "container", name], capture=True))[0]
        labels = data.get("Config", {}).get("Labels") or {}
        if (labels.get("com.docker.compose.project") != "homeserver"
                or name not in mapping
                or labels.get("com.docker.compose.service") != mapping[name]):
            raise RuntimeError(f"{name}: container estraneo o configurazione non corrispondente.")
        rows[name] = {"id": data["Id"], "status": data["State"]["Status"],
                      "restart": data["HostConfig"]["RestartPolicy"]["Name"]}
    return rows


def require_inactive(rows):
    active = [n for n, row in rows.items() if row["status"] not in INACTIVE]
    if active:
        raise RuntimeError("Prima arrestare ordinatamente i moduli attivi: " + ", ".join(active))


def set_no_restart(rows):
    require_inactive(rows)
    for name, row in rows.items():
        if row["restart"] != "no":
            run(["docker", "update", "--restart=no", row["id"]])


def prepare_music_paths(cfg):
    """Crea solo le due cartelle dichiarate, come utente Docker autorizzato.
    Nessun chown ricorsivo; rifiuta directory con proprietario errato.
    """
    import os
    spec = cfg["services"]["navidrome"]
    uid, gid = (int(v) for v in str(spec["user"]).split(":"))
    if uid == 0 or uid != os.getuid() or gid != os.getgid():
        raise RuntimeError("Esegui prepare music come utente PUID:PGID non root.")
    mounts = {v["target"]: v for v in spec["volumes"]}
    for target in ("/data", "/music"):
        path = Path(mounts[target]["source"])
        if path.is_symlink() or not path.is_absolute():
            raise RuntimeError("Percorso musica non valido.")
        path.mkdir(mode=0o750, parents=True, exist_ok=True)
        if path.stat().st_uid != uid or not os.access(path, os.R_OK | os.X_OK | (os.W_OK if target == "/data" else 0)):
            raise RuntimeError(f"Permessi da verificare: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "start-core", "boot-policy"])
    parser.add_argument("module", nargs="?", choices=sorted(MODULES))
    parser.add_argument("--apply", action="store_true", help="esegue il piano")
    args = parser.parse_args()
    if (args.action == "prepare") != (args.module is not None):
        parser.error("specificare il modulo soltanto con prepare")
    try:
        cfg = config()
        if args.action == "prepare":
            services = module_services(cfg, args.module)
            names = [cfg["services"][k].get("container_name", k) for k in services]
            current = inspect_known(cfg, MODULES[args.module].containers)
            require_inactive(current)
            command = COMPOSE + ["create", "--no-recreate"] + services
            print(shlex.join(command))
            print("Imposta restart=no per i container predisposti, senza avviarli.")
            if args.apply:
                if args.module == "music":
                    prepare_music_paths(cfg)
                run(command)
                rows = inspect_known(cfg, MODULES[args.module].containers)
                if set(rows) != set(names):
                    raise RuntimeError("Predisposizione incompleta: controllare i container.")
                set_no_restart(rows)
                final = inspect_known(cfg, names)
                require_inactive(final)
                if set(final) != set(names) or any(row["restart"] != "no" for row in final.values()):
                    raise RuntimeError("Politica di riavvio non confermata.")
        elif args.action == "boot-policy":
            rows = inspect_known(cfg, MANAGED_NAMES | set(RETIRED_NAMES))
            require_inactive(rows)
            print("Container presenti e inattivi: " + (", ".join(rows) or "nessuno"))
            print("Imposta restart=no; non modifica i servizi essenziali.")
            if args.apply:
                set_no_restart(rows)
                final = inspect_known(cfg, MANAGED_NAMES | set(RETIRED_NAMES))
                require_inactive(final)
                if set(rows) != set(final) or any(row["restart"] != "no" for row in final.values()):
                    raise RuntimeError("Politica di riavvio non confermata.")
        else:
            services = essential_services(cfg)
            names = [cfg["services"][k].get("container_name", k) for k in services]
            inspect_known(cfg, names)
            command = COMPOSE + ["up", "-d", "--no-recreate"] + services
            print(shlex.join(command))
            print("Non arresta né riavvia moduli applicativi già presenti.")
            if args.apply:
                run(command)
        print("Operazione completata." if args.apply else "Anteprima: nessuna modifica. Usa --apply per eseguire.")
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.CalledProcessError) as exc:
        # Evitare traceback/configurazioni complete e output di inspect con segreti.
        print(f"ERRORE: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
