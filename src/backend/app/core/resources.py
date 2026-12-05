"""Budget prudenziali, non limiti cgroup né stime misurate del consumo."""
import os

from fastapi import HTTPException

from .. import host_status

MIB = 1024 ** 2
GIB = 1024 ** 3
# Margini iniziali per l'avvio dell'intero gruppo, da calibrare sul server.
BUDGET_MIB = {
    "download": 2048, "download_http": 1280, "photos": 3200, "media": 1664,
    "files": 256, "conversion": 768, "compression": 1024, "music": 640,
}


def setting(key, default, low, high):
    raw = os.environ.get(key, str(default))
    try:
        value = int(raw)
    except ValueError:
        raise HTTPException(503, f"Configurazione non valida: {key}") from None
    if not low <= value <= high:
        raise HTTPException(503, f"Configurazione fuori intervallo: {key}")
    return value


def policy():
    return {
        "enabled": os.environ.get("CORE_RESOURCE_GUARD", "0") == "1",
        "reserve_memory_mib": setting("CORE_RESERVE_RAM_MIB", 512, 128, 8192),
        "reserve_disk_gib": setting("CORE_RESERVE_DISK_GIB", 20, 1, 1024),
        "max_cpu_temp_c": setting("CORE_MAX_CPU_TEMP_C", 85, 60, 95),
        "require_ac": os.environ.get("CORE_REQUIRE_AC", "0") == "1",
        "budgets_mib": BUDGET_MIB.copy(),
    }


def sample():
    # Letture host già utilizzate dalla pagina Stato del PC. Non si aggiungono
    # privilegi. La RAM disponibile include cache recuperabile, non la swap.
    memory = host_status.memory()
    disks = host_status.disks((("Dati", "/data/datadir"),))
    temps = [t["celsius"] for t in host_status.temperatures() if t["kind"] == "cpu"]
    return {
        "memory_available": memory["available"],
        "memory_total": memory["total"],
        "disk_available": disks[0]["available"] if disks else None,
        "cpu_temperature": max(temps, default=None),
        "ac_online": host_status.power()["ac_online"],
        "load": list(os.getloadavg()),
        "logical_cores": os.cpu_count(),
    }


def evaluate(target, measured, settings):
    if target == "eco":
        return {"allowed": True, "reasons": [], "warnings": [], "required_memory_mib": 0}
    required = settings["reserve_memory_mib"] + settings["budgets_mib"][target]
    reasons, warnings = [], []
    available = measured["memory_available"]
    disk = measured["disk_available"]
    temp = measured["cpu_temperature"]
    if available is None or available < required * MIB:
        reasons.append(f"RAM disponibile insufficiente o non rilevabile: richiesti {required} MiB")
    if disk is None or disk < settings["reserve_disk_gib"] * GIB:
        reasons.append("Spazio dati insufficiente o non rilevabile")
    if temp is None:
        warnings.append("Temperatura CPU non disponibile")
    elif temp >= settings["max_cpu_temp_c"]:
        reasons.append("Temperatura CPU oltre la soglia di avvio")
    if settings["require_ac"] and measured["ac_online"] is not True:
        reasons.append("Alimentazione di rete assente o non verificabile")
    return {"allowed": not reasons, "reasons": reasons, "warnings": warnings,
            "required_memory_mib": required}


def admit(target):
    settings = policy()
    if not settings["enabled"] or target == "eco":
        return
    result = evaluate(target, sample(), settings)
    if not result["allowed"]:
        raise HTTPException(409, "Avvio sospeso: " + "; ".join(result["reasons"]))
