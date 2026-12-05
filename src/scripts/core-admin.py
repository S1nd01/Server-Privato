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


def prepare_jdownloader_paths(cfg):
    """Fixed bind roots, interactive bcrypt login; never overwrite credentials."""
    import os
    import re
    import shutil
    import stat
    import tempfile
    spec = cfg["services"]["jdownloader"]
    env = spec["environment"]
    uid, gid = int(env["USER_ID"]), int(env["GROUP_ID"])
    if uid <= 0 or gid <= 0 or (uid, gid) != (os.getuid(), os.getgid()):
        raise RuntimeError("Esegui prepare download_http come utente PUID:PGID, senza sudo.")
    data = Path(cfg["services"]["backend"]["environment"]["HOST_DATA_DIR"])
    if not data.is_absolute() or data.is_symlink() or not data.is_dir():
        raise RuntimeError("DATA_DIR non valido.")
    mounts = {v["target"]: Path(v["source"]) for v in spec["volumes"]}
    expected = {"/config": data / "jdownloader/config", "/output": data / "media/downloads/jdownloader"}
    if mounts != expected:
        raise RuntimeError("Mount JDownloader non conformi.")
    for path in expected.values():
        current = data
        for part in path.relative_to(data).parts:
            current = current / part
            if current.is_symlink():
                raise RuntimeError("Link simbolico non ammesso nei percorsi JDownloader.")
            current.mkdir(mode=0o700, exist_ok=True)
            if not current.is_dir() or current.stat().st_uid != uid or not os.access(current, os.W_OK | os.X_OK):
                raise RuntimeError(f"Permessi da verificare: {current}")
    conf = expected["/config"]
    conf.chmod(0o700)
    password = conf / "webauth-htpasswd"
    if password.is_symlink():
        raise RuntimeError("Database autenticazione simbolico non ammesso.")
    if not password.exists():
        if not shutil.which("htpasswd"):
            raise RuntimeError("Installa apache2-utils (sudo apt install apache2-utils), poi ripeti il prepare.")
        if not sys.stdin.isatty():
            raise RuntimeError("Prima configurazione: serve un terminale interattivo per la password JDownloader.")
        fd, tmp = tempfile.mkstemp(prefix=".hs-webauth-", dir=conf)
        os.close(fd)
        try:
            print("Crea una password lunga e univoca per l'account admin di JDownloader.")
            subprocess.run(["htpasswd", "-B", "-c", tmp, "admin"], check=True)
            os.chmod(tmp, 0o600)
            os.link(tmp, password, follow_symlinks=False)
        finally:
            os.unlink(tmp)
    fd = os.open(password, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "r") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
            raise RuntimeError("Permessi del database autenticazione non sicuri.")
        if not any(re.fullmatch(r"[^:\s]+:\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53}", line.strip())
                   for line in stream.read(65536).splitlines()):
            raise RuntimeError("Database autenticazione privo di account bcrypt validi.")


def vpn_services(cfg):
    services = cfg["services"]
    names = by_name(cfg)
    if not {"gluetun", "qbittorrent"} <= names.keys():
        raise RuntimeError("VPN non configurata: esegui vpn-setup.sh con il file WireGuard.")
    gl, qb = names["gluetun"], names["qbittorrent"]
    selected = [gl, qb]
    validate_closure(cfg, selected)
    g, q = services[gl], services[qb]
    env = services.get("backend", {}).get("environment", {})
    if str(env.get("CORE_EXCLUSIVE_ENABLED", "0")) != "1" or str(env.get("CORE_REQUIRE_DOWNLOAD_VPN", "0")) != "1":
        raise RuntimeError("Abilita Core esclusivo e CORE_REQUIRE_DOWNLOAD_VPN=1 nel .env.")
    if (q.get("network_mode") != "service:" + gl or q.get("networks") or q.get("ports")
            or g.get("environment", {}).get("FIREWALL") != "on"
            or g.get("environment", {}).get("VPN_TYPE") != "wireguard"
            or g.get("environment", {}).get("FIREWALL_OUTBOUND_SUBNETS") != "10.89.14.0/27"
            or any(services[key].get("restart") != "no" for key in selected)):
        raise RuntimeError("Configurazione VPN non conforme alla variante Core.")
    return selected


def prepare_vpn(cfg, apply):
    """Migrazione da rete diretta: solo container fermi, nessun avvio o -v."""
    selected = vpn_services(cfg)
    names = ("gluetun", "qbittorrent")
    managed = MANAGED_NAMES | set(RETIRED_NAMES)
    require_inactive(inspect_known(cfg, managed))
    command = COMPOSE + ["create", "--force-recreate"] + selected
    print(shlex.join(command))
    print("Ricrea solo Gluetun e qBittorrent, conserva i mount, non avvia nulla.")
    if not apply:
        return
    # Verifica di nuovo dopo il tempo trascorso nella pianificazione.
    require_inactive(inspect_known(cfg, managed))
    run(command)
    final = inspect_known(cfg, managed)
    require_inactive(final)
    if not set(names) <= final.keys() or any(final[name]["restart"] != "no" for name in names):
        raise RuntimeError("Predisposizione VPN incompleta o politica restart non conforme.")
    mode = run(["docker", "inspect", "--format", "{{.HostConfig.NetworkMode}}", final["qbittorrent"]["id"]], capture=True).strip()
    if mode != "container:" + final["gluetun"]["id"]:
        raise RuntimeError("qBittorrent non condivide la rete del nuovo Gluetun.")


def local_archive_lock(cfg):
    """Same directory inode as backend and backup scripts. Caller closes fd."""
    import os
    import fcntl
    data = cfg["services"]["backend"]["environment"]["HOST_DATA_DIR"]
    try:
        fd = os.open(Path(data) / "panel", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except PermissionError as exc:
        # Keep the original exception type for callers that safely drop privileges.
        raise PermissionError(exc.errno, "Lock panel protetto: usa sudo per il comando amministrativo, non cambiare i permessi", exc.filename) from exc
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd
    except BaseException:
        os.close(fd)
        raise


def require_local_backup_idle():
    ids = run(["docker", "ps", "-aq"], capture=True).split()
    if not ids:
        return
    rows = json.loads(run(["docker", "inspect", "--type", "container", *ids], capture=True))
    for row in rows:
        labels = (row.get("Config") or {}).get("Labels") or {}
        if row.get("Name") == "/restic_job" or "hs.restic" in labels or labels.get("hs.gate") == "1":
            if row["State"]["Status"] not in INACTIVE:
                raise RuntimeError("Backup in corso o in stato non sicuro.")


def retire_restic_job(cfg, apply):
    """Never force-remove or remove volumes; preserve repository and snapshots."""
    import os
    fd = local_archive_lock(cfg)
    try:
        require_local_backup_idle()
        names = run(["docker", "ps", "-a", "--format", "{{.Names}}"], capture=True).splitlines()
        if "restic_job" not in names:
            print("Nessun restic_job presente.")
            return
        row = json.loads(run(["docker", "inspect", "--type", "container", "restic_job"], capture=True))[0]
        if row["Name"] != "/restic_job" or row["State"]["Status"] not in INACTIVE:
            raise RuntimeError("Job Restic non inattivo.")
        env = cfg["services"]["backend"]["environment"]
        conf = row.get("Config") or {}
        if ((conf.get("Labels") or {}).get("hs.gate") == "1"
                and conf.get("Image") == env.get("RESTIC_IMAGE")
                and any(m.get("Destination") == "/repo" and m.get("Source") == env.get("RESTIC_REPO_DIR")
                        for m in row.get("Mounts", []))):
            raise RuntimeError("Il job appartiene all'archivio corrente: usa il normale pannello Backup.")
        print("Rimuove soltanto il container fermo restic_job, non l'archivio o i volumi.")
        print("Se vuoi conservarne il log, esegui docker logs restic_job prima.")
        if apply:
            run(["docker", "rm", row["Id"]])
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "prepare-vpn", "start-core", "boot-policy", "retire-restic-job"])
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
                if args.module == "download_http":
                    require_inactive(inspect_known(cfg, MANAGED_NAMES | set(RETIRED_NAMES)))
                    if str(cfg["services"]["backend"]["environment"].get("CORE_EXCLUSIVE_ENABLED")) != "1":
                        raise RuntimeError("JDownloader richiede Core esclusivo.")
                    if str(cfg["services"]["backend"]["environment"].get("CORE_REQUIRE_DOWNLOAD_VPN", "0")) != "0":
                        raise RuntimeError("VPN Internet obbligatoria: JDownloader non ha un tunnel configurato.")
                    prepare_jdownloader_paths(cfg)
                run(command)
                rows = inspect_known(cfg, MODULES[args.module].containers)
                if set(rows) != set(names):
                    raise RuntimeError("Predisposizione incompleta: controllare i container.")
                set_no_restart(rows)
                final = inspect_known(cfg, names)
                require_inactive(final)
                if set(final) != set(names) or any(row["restart"] != "no" for row in final.values()):
                    raise RuntimeError("Politica di riavvio non confermata.")
        elif args.action == "prepare-vpn":
            prepare_vpn(cfg, args.apply)
        elif args.action == "retire-restic-job":
            retire_restic_job(cfg, args.apply)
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
