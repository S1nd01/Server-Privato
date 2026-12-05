#!/usr/bin/env python3
"""Monitor host opzionale. Nessun comando di arresto, nessun accesso a Docker."""
import argparse
import base64
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/backend"))
from app import host_status as host


def load_json(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, data):
    fd, name = tempfile.mkstemp(prefix=".pc-monitor-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def settings(path):
    result = {}
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() in {"DATA_DIR", "DIUN_NTFY_USER", "DIUN_NTFY_PASSWORD", "SMART_NTFY_TOPIC"}:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            result[key.strip()] = value
    return result


def notify(config, message):
    topic = config.get("SMART_NTFY_TOPIC") or "homeserver"
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", topic):
        raise ValueError("Topic ntfy non valido")
    headers = {"Title": "Homeserver - Stato del PC", "Priority": "4", "Content-Type": "text/plain; charset=utf-8"}
    user = config.get("DIUN_NTFY_USER")
    if user:
        credentials = (user + ":" + config.get("DIUN_NTFY_PASSWORD", "")).encode()
        headers["Authorization"] = "Basic " + base64.b64encode(credentials).decode("ascii")
    req = Request("http://127.0.0.1:2586/" + topic, data=message.encode(), headers=headers, method="POST")
    with build_opener(ProxyHandler({})).open(req, timeout=10) as response:
        if not 200 <= response.status < 300:
            raise OSError("Invio ntfy non riuscito")


def transition(state, key, observed, active_message, clear_message, send, *, initial_clear=False):
    """Due rilevamenti consecutivi, nessun falso OK da un sensore mancante.
    Lo stato notificato cambia solo dopo un invio riuscito."""
    row = state.setdefault(key, {})
    if observed is None:
        row["candidate"], row["count"] = None, 0
        return
    row["count"] = min(2, row.get("count", 0) + 1) if row.get("candidate") == observed else 1
    row["candidate"] = observed
    if row["count"] < 2:
        return
    previous = row.get("confirmed")
    if previous == observed:
        return
    if previous is None and not observed and not initial_clear:
        row["confirmed"] = False
        return
    send(active_message if observed else clear_message)
    row["confirmed"] = observed


def sample(data_dir, config, enable_notify):
    power, temps = host.power(), host.temperatures()
    storage = host.disks((("Dati", str(data_dir)), ("Foto", str(data_dir / "photos"))))
    cpu_temps = [t["celsius"] for t in temps if t["kind"] == "cpu"]
    battery = [b for b in power["batteries"] if b["status"] == "Discharging" and b["charge_percent"] is not None]
    ac = power["ac_online"]
    # Su host senza batteria non assumiamo un blackout.
    blackout = False if ac is True else True if ac is False and power["batteries"] else None
    low = any(b["charge_percent"] <= 20 for b in battery) if battery else False if ac is True else None
    disk_high = any(d["used"] / (d["used"] + d["available"]) >= .8 for d in storage if d["used"] + d["available"] > 0) if storage else None
    hot = max(cpu_temps) >= 85 if cpu_temps else None
    state_path = data_dir / "pc-monitor/state.json"
    state = load_json(state_path) if enable_notify else {}
    errors = []

    def send(message):
        if enable_notify:
            notify(config, message)

    conditions = [
        ("blackout", blackout, "Alimentazione esterna assente.", "Alimentazione esterna ripristinata."),
        ("low_battery", low, "Batteria in scarica: carica <=20%.", "Avviso batteria rientrato."),
        ("hot_cpu", hot, "CPU: almeno due rilevamenti >=85 °C.", "Temperatura CPU sotto 85 °C."),
        ("disk", disk_high, "Filesystem dati: almeno due rilevamenti >=80%.", "Spazio dati sotto 80%."),
    ]
    for key, observed, on, off in conditions:
        try:
            transition(state, key, observed, on, off, send)
        except (OSError, ValueError) as exc:
            errors.append(key)
            print("Notifica non riuscita:", key, type(exc).__name__, file=sys.stderr)
    if enable_notify:
        save(state_path, state)
    report = {"timestamp": time.time(), "notifications_enabled": enable_notify,
              "notification_errors": errors, "power": power, "temperatures": temps, "fans": host.fans()}
    save(data_dir / "pc-monitor/report.json", report)
    return 1 if errors else 0


def smart_summary(raw, device):
    nvme = raw.get("nvme_smart_health_information_log") or {}
    status = raw.get("smart_status") or {}
    fields = ("percentage_used", "available_spare", "critical_warning", "media_errors",
              "unsafe_shutdowns", "power_on_hours", "data_units_written", "num_err_log_entries")
    return {"device": device, "model": raw.get("model_name"),
            "passed": status.get("passed"), "temperature": (raw.get("temperature") or {}).get("current"),
            **{key: nvme.get(key) for key in fields}}


def smart(data_dir, devices, sudo):
    rows = []
    for dev in devices:
        if not re.fullmatch(r"/dev/[a-zA-Z0-9_-]+", dev):
            raise ValueError("Dispositivo non valido")
        cmd = (["sudo", "-n"] if sudo else []) + ["smartctl", "-j", "-H", "-A", "-i", dev]
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=30, check=False)
            raw = json.loads(p.stdout)
            # Bit 0/1: comando o apertura disco falliti. Gli altri bit possono segnalare guasti reali.
            if p.returncode < 0 or p.returncode & 3 or not raw.get("smart_status"):
                raise ValueError("SMART non leggibile")
            rows.append(smart_summary(raw, dev))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            rows.append({"device": dev, "error": "SMART non leggibile"})
    save(data_dir / "pc-monitor/smart.json", {"timestamp": time.time(), "devices": rows})
    return 1 if any("error" in row for row in rows) else 0


def run_monitor(data_dir, config, args):
    # La directory panel appartiene al backend e contiene anche il DB degli account.
    # I report host hanno una directory separata, visibile al backend in sola lettura.
    directory = data_dir / "pc-monitor"
    directory.mkdir(mode=0o700, exist_ok=True)
    with (directory / "monitor.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Monitor già in esecuzione.")
            return 0
        if args.smart_device:
            result = smart(data_dir, args.smart_device, args.sudo_smart)
        else:
            result = sample(data_dir, config, args.notify)
        if result == 0:
            print("Report SMART aggiornato." if args.smart_device else "Report Stato del PC aggiornato.")
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--notify", action="store_true", help="Invia avvisi ntfy; senza questo flag solo telemetria")
    parser.add_argument("--smart-device", action="append", default=[], help="Solo lettura SMART, ripetibile")
    parser.add_argument("--sudo-smart", action="store_true", help="Usa sudo -n solo per smartctl se già autorizzato")
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error("Eseguire come utente del progetto, non come root")
    config = settings(ROOT / ".env") if (ROOT / ".env").is_file() else {}
    raw_dir = args.data_dir or config.get("DATA_DIR")
    if not raw_dir:
        parser.error("Impostare DATA_DIR o --data-dir")
    data_dir = Path(raw_dir).expanduser().resolve()
    if not data_dir.is_dir():
        parser.error("DATA_DIR non trovata")
    try:
        return run_monitor(data_dir, config, args)
    except PermissionError:
        parser.exit(2, f"Permessi insufficienti in {data_dir / 'pc-monitor'}. "
                    "Prepara solo questa cartella per l'utente del progetto (docs/stato-pc.md).\n")
    except OSError as exc:
        parser.exit(2, f"Monitor host: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
