#!/usr/bin/env python3
"""Crea un checkpoint locale delle immagini effettivamente in uso (nessun riavvio)."""
import argparse
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def docker(*args):
    return subprocess.check_output(["docker", *args], cwd=ROOT, text=True).strip()


def capture(project, ids, stamp):
    services = {}
    manifest = {}
    for cid in ids:
        # Non leggere/configurare o salvare variabili di ambiente dei container.
        info = docker("inspect", "--format",
                      '{{json .Config.Labels}}\t{{.Image}}\t{{.State.Running}}', cid)
        labels, image, running = info.split("\t")
        labels = json.loads(labels)
        if labels.get("com.docker.compose.project") != project:
            raise ValueError("Container di un altro progetto")
        if labels.get("com.docker.compose.oneoff", "").lower() == "true":
            continue
        service = labels.get("com.docker.compose.service", "")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", service):
            raise ValueError("Nome servizio non valido")
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise ValueError("ID immagine non valido")
        if service in manifest and manifest[service]["image_id"] != image:
            raise ValueError("Repliche con immagini diverse: rollback manuale necessario")
        tag = f"homeserver-rollback/{service.lower()}:{stamp}"
        row = manifest.setdefault(service, {"image_id": image, "tag": tag, "running": False})
        row["running"] |= running == "true"
        services[service] = {"image": tag, "pull_policy": "never"}
    if not manifest:
        raise ValueError("Nessun servizio Compose trovato")
    return services, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Crea tag locali e file checkpoint")
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    project = json.loads(docker("compose", "config", "--format", "json"))["name"]
    ids = docker("compose", "ps", "-a", "-q").splitlines()
    services, manifest = capture(project, ids, stamp.lower())
    if not args.apply:
        print(json.dumps({"project": project, "services": manifest}, indent=2))
        print("Simulazione: nessun tag o file creato. Usa --apply per salvare.")
        return
    target = ROOT / "backups" / "rollback" / stamp
    target.mkdir(mode=0o700, parents=True, exist_ok=False)
    for row in manifest.values():
        docker("image", "tag", row["image_id"], row["tag"])
    # Compose accetta JSON; un'estensione .json rende esplicito il formato.
    for name, value in [
        ("images.json", {"services": services}),
        ("manifest.json", {"project": project, "commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(), "services": manifest}),
    ]:
        path = target / name
        with path.open("x") as stream:
            json.dump(value, stream, indent=2)
        path.chmod(0o600)
    print(f"Checkpoint: {target}")
    print("Non è un backup dei dati. Non eliminare le immagini/tag prima del collaudo.")


if __name__ == "__main__":
    main()
