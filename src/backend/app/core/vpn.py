"""Read-only VPN state and fail-closed admission for the exclusive Download module.

Docker topology and health are indicators, not independent leak tests.
No secret, external IP, arbitrary Docker command or VPN control endpoint.
"""
import os

from fastapi import APIRouter, Depends, HTTPException

from ..auth import require_admin

router = APIRouter(prefix="/api/vpn", tags=["vpn"], dependencies=[Depends(require_admin)])


def required():
    return os.environ.get("CORE_REQUIRE_DOWNLOAD_VPN", "0") != "0"


def evaluate(containers):
    qbt, gl = containers.get("qbittorrent"), containers.get("gluetun")
    mode = (qbt.attrs.get("HostConfig") or {}).get("NetworkMode", "") if qbt else ""
    attached = bool(qbt and gl and mode == "container:" + gl.id)
    health = (gl.attrs.get("State") or {}).get("Health", {}).get("Status") if gl else None
    # Fixed configuration from our compose overlay. Never return the raw Env.
    env = dict(item.split("=", 1) for item in ((gl.attrs.get("Config") or {}).get("Env") or [])
               if isinstance(item, str) and "=" in item) if gl else {}
    firewall_configured = bool(gl and env.get("FIREWALL") == "on"
                               and env.get("VPN_TYPE") == "wireguard"
                               and env.get("FIREWALL_OUTBOUND_SUBNETS") == "10.89.14.0/27")
    enforced = required() or bool(gl) or str(mode).startswith("container:")
    compatible = bool(qbt and attached and firewall_configured)
    direct = bool(qbt and not enforced and mode and not str(mode).startswith("container:"))
    ready = bool(compatible and gl.status == "running" and health == "healthy")
    if not qbt:
        state, detail = "not_prepared", "qBittorrent non predisposto."
    elif direct:
        state, detail = "direct", "Connessione diretta: traffico qBittorrent NON protetto dalla VPN."
    elif not gl:
        state, detail = "missing", "Gluetun mancante o configurazione di rete non verificabile."
    elif not compatible:
        state, detail = "mismatch", "Rete o configurazione firewall non conforme: predisponi nuovamente la VPN."
    elif gl.status != "running":
        state, detail = "stopped", "VPN predisposta ma spenta."
    elif not ready:
        state, detail = "unhealthy", "Tunnel non confermato dal controllo di salute di Gluetun."
    elif qbt.status != "running":
        state, detail = "ready_to_start", "Gluetun healthy; qBittorrent non in esecuzione."
    else:
        state, detail = "ready", "Rete condivisa e Gluetun healthy; verifica IP e kill switch separatamente."
    return {"state": state, "detail": detail, "required": required(),
            "gluetun": gl.status if gl else "not_created",
            "qbittorrent": qbt.status if qbt else "not_created",
            "health": health, "attached": attached,
            "firewall_configured": firewall_configured,
            "preflight_ok": direct or compatible,
            "start_allowed": direct or ready,
            "traffic_allowed": bool((direct or ready) and qbt.status == "running")}


def require_preflight(containers):
    state = evaluate(containers)
    if not state["preflight_ok"]:
        raise HTTPException(409, state["detail"])


def require_ready(containers, *, traffic=False):
    state = evaluate(containers)
    if not state["traffic_allowed" if traffic else "start_allowed"]:
        raise HTTPException(409, state["detail"])


@router.get("")
def status():
    # Local import avoids cycle; inventory already checks project labels.
    from . import orchestrator
    return evaluate(orchestrator.current_inventory())
