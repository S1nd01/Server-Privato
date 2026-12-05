"""Telemetria Linux in sola lettura, senza Docker, shell o accesso ai dispositivi."""
import os
import json
import re
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

SYS = Path("/sys/class")
PROC = Path("/proc")
_lock = threading.Lock()
_previous_cpu = None
_cached_at = 0.0
_cached = None


def read(path):
    try:
        return path.read_text().strip()
    except (OSError, UnicodeError):
        return None


def number(path):
    try:
        return int(read(path))
    except (TypeError, ValueError):
        return None


def entries(path, pattern="*"):
    try:
        return sorted(path.glob(pattern))
    except OSError:
        return []


def ratio(a, b):
    return round(a * 100 / b, 1) if a is not None and a >= 0 and b and b > 0 else None


def power(root=SYS / "power_supply"):
    batteries, adapters = [], []
    for p in entries(root):
        kind = read(p / "type")
        if kind == "Battery":
            if number(p / "present") == 0:
                continue
            full, design = number(p / "energy_full"), number(p / "energy_full_design")
            charge_full, charge_design = number(p / "charge_full"), number(p / "charge_full_design")
            health = ratio(full, design)
            if health is None:
                health = ratio(charge_full, charge_design)
            capacity = number(p / "capacity")
            status = read(p / "status")
            rate = number(p / "power_now")
            energy = number(p / "energy_now")
            # Non stimare autonomia da una lettura a corrente zero o in carica.
            remaining = round(energy / rate * 3600) if status == "Discharging" and rate and rate > 0 and energy is not None and energy >= 0 else None
            if remaining is None and status == "Discharging":
                charge, current = number(p / "charge_now"), number(p / "current_now")
                if charge is not None and charge >= 0 and current and current > 0:
                    remaining = round(charge / current * 3600)
            batteries.append({
                "name": p.name, "status": status, "charge_percent": capacity if capacity is not None and 0 <= capacity <= 100 else None,
                "health_percent": health, "cycles": number(p / "cycle_count"),
                "charge_full_mah": charge_full / 1000 if charge_full is not None else None,
                "charge_design_mah": charge_design / 1000 if charge_design is not None else None,
                "energy_full_wh": round(full / 1e6, 2) if full is not None else None,
                "energy_design_wh": round(design / 1e6, 2) if design is not None else None,
                "remaining_seconds": remaining,
                "charge_start_percent": number(p / "charge_control_start_threshold"),
                "charge_stop_percent": number(p / "charge_control_end_threshold"),
            })
        elif kind in ("Mains", "USB", "USB_C", "USB_PD", "USB_PD_DRP"):
            online = number(p / "online")
            if online in (0, 1):
                adapters.append(bool(online))
    ac = any(adapters) if adapters else None
    return {"ac_online": ac, "batteries": batteries}


def temperatures(root=SYS):
    result = []
    cpu_drivers = {"coretemp", "k10temp", "zenpower", "cpu_thermal"}
    for p in entries(root / "hwmon", "hwmon*"):
        driver = read(p / "name") or p.name
        for f in entries(p, "temp*_input"):
            value = number(f)
            if value is None or not -40000 <= value <= 150000:
                continue
            prefix = f.name.removesuffix("_input")
            label = read(p / (prefix + "_label")) or prefix
            kind = "cpu" if driver in cpu_drivers else "storage" if driver in {"nvme", "drivetemp"} else "other"
            result.append({"id": p.name + "/" + prefix, "label": driver + " · " + label,
                           "kind": kind, "celsius": round(value / 1000, 1)})
    if not any(t["kind"] == "cpu" for t in result):
        for p in entries(root / "thermal", "thermal_zone*"):
            kind = read(p / "type") or p.name
            value = number(p / "temp")
            if value is not None and -40000 <= value <= 150000:
                result.append({"id": p.name, "label": kind, "kind": "cpu" if kind in {"x86_pkg_temp", "cpu-thermal", "cpu_thermal", "soc_thermal"} else "other",
                               "celsius": round(value / 1000, 1)})
    return result[:128]


def memory(proc=PROC):
    values = {}
    for line in (read(proc / "meminfo") or "").splitlines():
        key, _, rest = line.partition(":")
        if key in {"MemTotal", "MemAvailable", "SwapTotal", "SwapFree"}:
            try:
                values[key] = int(rest.split()[0]) * 1024
            except (ValueError, IndexError):
                pass
    return {"total": values.get("MemTotal"), "available": values.get("MemAvailable"),
            "swap_total": values.get("SwapTotal"), "swap_free": values.get("SwapFree")}


def cpu_sample(proc=PROC):
    try:
        fields = (read(proc / "stat") or "").splitlines()[0].split()
        nums = list(map(int, fields[1:9]))
        return sum(nums), nums[3] + nums[4]
    except (IndexError, ValueError):
        return None


def cpu_percent(old, new):
    if old is None or new is None:
        return None
    total, idle = new[0] - old[0], new[1] - old[1]
    if total <= 0 or not 0 <= idle <= total:
        return None
    return round(100 * (total - idle) / total, 1)


def disks(paths=(("Dati", "/data/datadir"), ("Foto", "/data/photos"))):
    groups = {}
    for label, path in paths:
        try:
            dev = os.stat(path).st_dev
            usage = shutil.disk_usage(path)
        except OSError:
            continue
        row = groups.setdefault(dev, {"labels": [], "total": usage.total, "used": usage.used, "available": usage.free})
        row["labels"].append(label)
    return list(groups.values())


def fans(root=SYS):
    result = []
    for p in entries(root / "hwmon", "hwmon*"):
        driver = read(p / "name") or p.name
        for f in entries(p, "fan*_input"):
            rpm = number(f)
            if rpm is not None and 0 <= rpm <= 100000:
                result.append({"id": p.name + "/" + f.name, "label": driver + " · " + f.name.removesuffix("_input"), "rpm": rpm})
    return result[:64]


def read_report(path, max_age):
    """Report opzionale del monitor host. Un file vecchio non equivale a un monitor attivo."""
    try:
        with path.open() as f:
            raw = f.read(65537)
        if len(raw) > 65536:
            return None
        data = json.loads(raw)
        age = time.time() - float(data["timestamp"])
        if not 0 <= age < max_age:
            return None
        return data
    except (OSError, ValueError, TypeError, KeyError):
        return None


def snapshot():
    global _previous_cpu, _cached, _cached_at
    with _lock:
        now = time.monotonic()
        if _cached is not None and now - _cached_at < 2:
            return _cached
        sample = cpu_sample()
        cpu = cpu_percent(_previous_cpu, sample)
        _previous_cpu = sample
        try:
            uptime = int(float((read(PROC / "uptime") or "").split()[0]))
        except (ValueError, IndexError):
            uptime = None
        model = None
        for line in (read(PROC / "cpuinfo") or "").splitlines():
            if line.partition(":")[0].strip() in {"model name", "Hardware"}:
                model = line.partition(":")[2].strip()
                break
        _cached = {
            "sampled_at": datetime.now(timezone.utc).isoformat(),
            "cpu": {"model": model, "logical_cores": os.cpu_count(), "percent": cpu, "load": list(os.getloadavg())},
            "uptime_seconds": uptime, "memory": memory(), "power": power(),
            "temperatures": temperatures(), "fans": fans(), "disks": disks(),
            "monitor": read_report(Path("/data/datadir/pc-monitor/report.json"), 300),
            "smart": read_report(Path("/data/datadir/pc-monitor/smart.json"), 172800),
        }
        _cached_at = now
        return _cached
