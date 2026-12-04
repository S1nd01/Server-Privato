#!/usr/bin/env python3
"""Verifica della VM prima del cutover. Non avvia container e non stampa i valori di .env."""
import argparse
import ipaddress
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def settings(path):
    values = {}
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values.setdefault(key, value)
    return values


def validate_paths(env):
    issues = []
    data = env.get("DATA_DIR", "")
    if not data or not Path(data).is_absolute() or not Path(data).is_dir():
        issues.append("DATA_DIR deve essere una directory assoluta esistente nella VM")
    for key in ("RESTIC_PASSWORD_FILE", "BACKUP_PASSPHRASE_FILE", "WIREGUARD_KEY_FILE"):
        value = env.get(key, "")
        if value and (not Path(value).is_absolute() or not Path(value).is_file()
                      or Path(value).stat().st_size == 0):
            issues.append(key + ": file non disponibile")
        elif value and Path(value).stat().st_mode & 0o077:
            issues.append(key + ": limitare i permessi a 0600")
    if not env.get("RESTIC_PASSWORD_FILE"):
        issues.append("RESTIC_PASSWORD_FILE non configurato")
    disk = env.get("BACKUP_DISK_DIR", "")
    if disk:
        path = Path(disk)
        if not path.is_dir() or not (path / ".homeserver-backup").is_file() or not os.path.ismount(path):
            issues.append("Disco Restic esterno non montato nella VM (collegarlo per il collaudo)")
    repo = env.get("RESTIC_REPO_DIR", "")
    if not repo or not Path(repo).is_dir():
        issues.append("RESTIC_REPO_DIR non disponibile")
    return issues


def validate_compose(config, addresses):
    issues = []
    for name, service in config["services"].items():
        for port in service.get("ports", []):
            host = port.get("host_ip", "0.0.0.0")
            if host not in ("0.0.0.0", "::", "127.0.0.1", "::1") and host not in addresses:
                issues.append(name + ": IP di bind non assegnato alla VM")
            if name in ("backend", "docker-gate", "unbound"):
                issues.append(name + ": porta host inattesa")
            if name == "frontend" and host != "127.0.0.1":
                issues.append("frontend: mantenere bind localhost")
        for mount in service.get("volumes", []):
            if isinstance(mount, dict) and mount.get("type") == "bind":
                source = mount.get("source", "")
                if not source or not Path(source).exists():
                    issues.append(name + ": percorso bind non disponibile (target " + mount.get("target", "?") + ")")
    return sorted(set(issues))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-kvm-guest", action="store_true")
    args = parser.parse_args()
    try:
        env = settings(ROOT / ".env")
        issues = validate_paths(env)
        if args.require_kvm_guest:
            virt = subprocess.run(["systemd-detect-virt", "--vm"], capture_output=True, text=True)
            if virt.stdout.strip() != "kvm":
                issues.append("Non rilevata una VM KVM")
        raw = subprocess.check_output(["docker", "compose", "config", "--format", "json"],
                                      cwd=ROOT, stderr=subprocess.DEVNULL, timeout=60)
        config = json.loads(raw)
        interfaces = json.loads(subprocess.check_output(["ip", "-j", "addr", "show"], timeout=15))
        addresses = {info["local"] for item in interfaces for info in item.get("addr_info", [])}
        issues += validate_compose(config, addresses)
        print(json.dumps({"project": config["name"], "services": len(config["services"]),
                          "passed": not issues, "issues": issues}, indent=2, ensure_ascii=False))
        return 0 if not issues else 1
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print("ERRORE: verifica impossibile. Controlla .env, Docker Compose e iproute2 localmente.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
