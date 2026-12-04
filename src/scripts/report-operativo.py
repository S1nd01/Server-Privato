#!/usr/bin/env python3
"""Diagnostica locale in sola lettura: non stampa .env, segreti o configurazioni Docker."""
import argparse
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def settings(path):
    # sync-env.sh salva i percorsi come KEY=valore, non eseguire il file come shell.
    values = {}
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values.setdefault(key, value)
    return values


def read_json(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def age_hours(value, now):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None or dt > now:
            return None
        return round((now - dt).total_seconds() / 3600, 2)
    except (ValueError, TypeError, AttributeError):
        return None


def backup_status(panel, repo, now, rpo_hours):
    state = read_json(panel / "backup.json")
    restore = read_json(panel / "restore-verified.json")
    age = age_hours(state.get("last_complete_backup_at"), now)
    verified = restore if restore.get("repo") == repo else {}
    return {
        "last_recorded_complete_age_hours": age,
        "rpo_target_hours": rpo_hours,
        "recorded_rpo": "unknown" if age is None else ("met" if age <= rpo_hours else "missed"),
        "last_file_restore_age_hours": age_hours(verified.get("at"), now),
        "file_restore_duration_seconds": verified.get("duration_seconds"),
        "note": "Stato locale indicativo; non certifica disponibilità dello snapshot o RTO applicativo.",
    }


def host_status(data):
    disk = shutil.disk_usage(data)
    mem = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, _, value = line.partition(":")
            if key in {"MemTotal", "MemAvailable", "SwapTotal", "SwapFree"}:
                mem[key + "_kib"] = int(value.split()[0])
    except OSError:
        pass
    return {"cpu_count": os.cpu_count(), "load_1_5_15": os.getloadavg(),
            "data_free_bytes": disk.free, "data_total_bytes": disk.total,
            "data_used_percent": round(100 * disk.used / disk.total, 1),
            "memory": mem}


def docker_status():
    try:
        rows = subprocess.check_output(
            ["docker", "compose", "ps", "-a", "--format", "json"],
            cwd=ROOT, text=True, timeout=30, stderr=subprocess.DEVNULL).strip()
        if not rows:
            return []
        parsed = json.loads(rows) if rows.startswith("[") else [
            json.loads(line) for line in rows.splitlines()]
        return [{"service": r.get("Service"), "state": r.get("State"),
                 "health": r.get("Health"), "exit_code": r.get("ExitCode")} for r in parsed]
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rpo-hours", type=int, default=168)
    args = parser.parse_args()
    if args.rpo_hours <= 0:
        parser.error("RPO deve essere positivo")
    values = settings(ROOT / ".env")
    if not values.get("DATA_DIR"):
        parser.error("DATA_DIR non configurato")
    data = Path(values["DATA_DIR"])
    if not data.is_dir():
        parser.error("DATA_DIR non disponibile")
    repo = values.get("RESTIC_REPO_DIR") or str(data / "backups/restic")
    disk = values.get("BACKUP_DISK_DIR")
    mounted = (subprocess.run(["mountpoint", "-q", "--", disk]).returncode == 0
               and (Path(disk) / ".homeserver-backup").is_file()) if disk else None
    now = datetime.now(timezone.utc)
    result = {"at": now.isoformat(), "host": host_status(data),
              "backup_disk_mounted": mounted,
              "backup": backup_status(data / "panel", repo, now, args.rpo_hours),
              "containers": docker_status()}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
