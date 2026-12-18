"""Produce a board-local, no-network catalogue for the isolated release candidate."""
from html import escape
from pathlib import Path
from uuid import uuid4

from generate import catalog

ROOT = Path(__file__).resolve().parents[2]
GROUPS = (
    ("Streaming", ("jellyfin", "plex", "seerr", "maintainerr")),
    ("Foto", ("immich", "immich-ml")),
    ("Downloader", ("download",)),
    ("Utility", ("scambio", "syncthing", "compressione", "convertx")),
    ("Sicurezza", ("vaultwarden", "pihole")),
    ("Altro", ("uptime-kuma", "beszel", "ntfy", "telegram", "portainer", "manutenzione", "tailscale")),
)


def add_catalog(board, content):
    """Add native private board widgets; names only, never URLs or global app records."""
    if (board.get("name") != "pilot-admin-board" or board.get("isPublic") is not False
            or board.get("items") != [] or len(board.get("sections", [])) != 1):
        raise ValueError("Il catalogo richiede il canvas admin privato e vuoto del pilot")
    if len(content.get("items", [])) != 1 or content["items"][0]["kind"] != "iframe":
        raise ValueError("Il primo elemento deve essere il widget controlli")
    services = catalog(ROOT / "src/backend/app/services.py")
    service_ids = [sid for _, svc_ids in GROUPS for sid in svc_ids]
    if len(set(service_ids)) != len(service_ids) or set(service_ids) != set(services) - {"romm"}:
        raise ValueError("Il catalogo FastAPI pilot non coincide con le categorie ammesse")
    canvas = board["sections"][0]["id"]
    y = {layout["layoutId"]: layout["yOffset"] + layout["height"]
         for layout in content["items"][0]["layouts"]}
    for index, (title, sids) in enumerate(GROUPS):
        section_id = uuid4().hex
        section = {"id": section_id, "kind": "container",
                   "options": {"title": title, "showLabel": True, "collapsible": True}, "layouts": []}
        item = {"id": uuid4().hex, "kind": "notebook", "integrationIds": [], "advancedOptions": {},
                "options": {"content": "<ul>" + "".join(
                    "<li><p>" + escape(services[sid]["name"]) + "</p></li>" for sid in sids
                ) + "</ul>", "showToolbar": False, "allowReadOnlyCheck": False}, "layouts": []}
        rows = 8
        for layout in board["layouts"]:
            ident, cols = layout["id"], layout["columnCount"]
            per_row = 3 if cols >= 12 else 1
            width = cols // per_row
            section["layouts"].append({"layoutId": ident, "parentSectionId": canvas,
                                       "xOffset": index % per_row * width,
                                       "yOffset": y[ident] + (index // per_row) * rows,
                                       "width": width, "height": rows})
            item["layouts"].append({"layoutId": ident, "sectionId": section_id, "xOffset": 0,
                                    "yOffset": 0, "width": width, "height": rows})
        content["sections"].append(section)
        content["items"].append(item)
    return content
