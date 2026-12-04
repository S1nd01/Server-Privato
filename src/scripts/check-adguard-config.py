#!/usr/bin/env python3
"""Verifica il Compose opzionale AdGuard senza avviare container."""
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def config(*files, **values):
    cmd = ["docker", "compose", "--env-file", "/dev/null"]
    for file in files:
        cmd.extend(["-f", file])
    cmd.extend(["config", "--format", "json"])
    env = dict(os.environ, **values)
    for key in ("COMPOSE_FILE", "COMPOSE_PROJECT_NAME", "ADGUARD_IMAGE"):
        env.pop(key, None)
    return json.loads(subprocess.check_output(cmd, cwd=ROOT, env=env))


def ports(service):
    return {(p.get("host_ip"), str(p["published"]), p["target"], p["protocol"])
            for p in service["ports"]}


pilot = config("compose.adguard.yml")
service = pilot["services"]["adguard"]
assert pilot["name"] == "homeserver-adguard"
assert set(pilot["services"]) == {"adguard"}
assert ports(service) == {("127.0.0.1", "8054", 3000, "tcp"),
                          ("127.0.0.1", "1053", 53, "tcp"),
                          ("127.0.0.1", "1053", 53, "udp")}
assert pilot["networks"]["dns"]["external"]
assert pilot["networks"]["dns"]["name"] == "homeserver_dns"
assert set(service["networks"]) == {"dns"}
assert service["read_only"] and not service.get("privileged", False)
assert service["user"] == "65534:65534"
assert str(service["sysctls"]["net.ipv4.ip_unprivileged_port_start"]) == "53"
assert service["cap_drop"] == ["ALL"]
assert service["cap_add"] == ["NET_BIND_SERVICE"]
assert set(v["target"] for v in service["volumes"]) == {
    "/opt/adguardhome/conf", "/opt/adguardhome/work"}
assert all(v["type"] == "volume" for v in service["volumes"])
prod = config("compose.adguard.yml", "compose.adguard.production.yml",
              ADGUARD_DNS_BIND="192.0.2.10")
assert ports(prod["services"]["adguard"]) == {
    ("127.0.0.1", "8054", 3000, "tcp"), ("192.0.2.10", "53", 53, "tcp"),
    ("192.0.2.10", "53", 53, "udp")}
env = dict(DATA_DIR="/__hs_data__", TZ="UTC", PIHOLE_PASSWORD="test",
           IMMICH_DB_PASSWORD="test", ROMM_DB_PASSWORD="test",
           ROMM_DB_ROOT_PASSWORD="test", ROMM_AUTH_SECRET_KEY="test",
           PIHOLE_WEB_BIND="127.0.0.1")
legacy = config("compose.yaml", "compose.override.yml",
                "compose.pihole-web-only.yml", **env)
assert ports(legacy["services"]["pihole"]) == {("127.0.0.1", "8053", 80, "tcp")}
assert not legacy["services"]["unbound"].get("ports")
print("OK: isolamento, volumi, porte di prova e migrazione DNS")
