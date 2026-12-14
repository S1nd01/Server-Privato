#!/usr/bin/env python3
"""Build a native Homarr 2 board-content payload from an empty private board."""
import argparse
import json
from pathlib import Path
from uuid import uuid4

def build_content(board, plan, app_ids):
    if (board.get("isPublic") is not False
            or not board.get("name", "").startswith("homeserver-pilot-")
            or board.get("items") != []
            or len(board.get("sections", [])) != 1):
        raise ValueError("Serve una nuova scheda privata homeserver-pilot-* e priva di contenuto")
    root = board["sections"][0]
    if root.get("kind") != "empty" or root.get("xOffset") != 0 or root.get("yOffset") != 0:
        raise ValueError("Il canvas deve avere una sola sezione principale")
    layouts = board.get("layouts", [])
    if not layouts or len({l["id"] for l in layouts}) != len(layouts):
        raise ValueError("Mancano gli ID dei layout reali")
    for layout in layouts:
        if (layout.get("leftGutterColumnCount", 0) or layout.get("rightGutterColumnCount", 0)
                or not 1 <= layout["columnCount"] <= 24):
            raise ValueError("Sono supportati solo layout senza barre laterali e con 1–24 colonne")
    if len({l.get("breakpoint") for l in layouts}) != len(layouts):
        raise ValueError("I breakpoint dei layout devono essere distinti")
    if not any(l.get("breakpoint") == 0 for l in layouts):
        raise ValueError("Manca il layout Mobile")
    sections = [{key: root[key] for key in ("id", "kind", "xOffset", "yOffset")}]
    if root.get("name"):
        sections[0]["name"] = root["name"]
    items, y = [], {l["id"]: 0 for l in layouts}
    used_apps = set()
    for group in plan["sections"]:
        section_id = uuid4().hex
        section = {"id": section_id, "kind": "container", "collapsed": False,
                   "options": {"title": group["title"], "showLabel": True, "collapsible": True},
                   "layouts": []}
        sections.append(section)
        for l in layouts:
            ident, cols = l["id"], l["columnCount"]
            rows = max(1, (len(group["apps"]) + cols - 1) // cols)
            section["layouts"].append({"layoutId": ident, "parentSectionId": root["id"],
                                       "xOffset": 0, "yOffset": y[ident], "width": cols, "height": rows})
            y[ident] += rows
        for index, app in enumerate(group["apps"]):
            app_id = app_ids[app["href"]]
            if not isinstance(app_id, str) or not app_id or app_id in used_apps:
                raise ValueError("Ogni tessera richiede un ID app Homarr non vuoto e distinto")
            used_apps.add(app_id)
            items.append({"id": uuid4().hex, "kind": "app",
                          "options": {"appId": app_id, "openIn": "newTab", "showTitle": True},
                          "integrationIds": [], "advancedOptions": {},
                          "layouts": [{"layoutId": l["id"], "sectionId": section_id,
                                       "xOffset": index % l["columnCount"],
                                       "yOffset": index // l["columnCount"], "width": 1, "height": 1}
                                      for l in layouts]})
    return {"sections": sections, "items": items}

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", type=Path, required=True, help="Board object from board.getBoardByName")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--app-ids", type=Path, required=True, help="JSON object mapping each href to its returned App ID")
    args = parser.parse_args()
    board, plan, ids = (json.loads(p.read_text()) for p in (args.board, args.manifest, args.app_ids))
    print(json.dumps(build_content(board, plan, ids), ensure_ascii=False, indent=2))
