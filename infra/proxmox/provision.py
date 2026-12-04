#!/usr/bin/env python3
"""Piano e creazione esplicita di guest nuovi su Proxmox VE. Nessun avvio o modifica di guest esistenti."""
import argparse
import ipaddress
import json
import os
import platform
import re
import shlex
import subprocess
from pathlib import Path

ROLES = ("homeserver", "dns", "access")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}")
MEDIA = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*:(?:iso|vztmpl)/[A-Za-z0-9][A-Za-z0-9_.+-]*")


def validate(config):
    if set(config) != {"bridge", "storage", "iso", "template", "guests"}:
        raise ValueError("Chiavi di configurazione non valide")
    for key in ("bridge", "storage"):
        if not isinstance(config[key], str) or not TOKEN.fullmatch(config[key]):
            raise ValueError("Bridge/storage non valido")
    for key, kind in (("iso", ":iso/"), ("template", ":vztmpl/")):
        v = config[key]
        if not isinstance(v, str) or not MEDIA.fullmatch(v) or kind not in v:
            raise ValueError("Volume ISO/template non valido")
    if set(config["guests"]) != set(ROLES):
        raise ValueError("Servono le tre definizioni guest")
    ids, addresses = set(), set()
    for role, g in config["guests"].items():
        keys = {"vmid", "cores", "memory", "disk_gib"}
        if role != "homeserver":
            keys |= {"ip", "gateway"}
        if set(g) != keys:
            raise ValueError("Campi guest non validi: " + role)
        for key, low, high in (("vmid", 100, 999999999), ("cores", 1, 128),
                               ("memory", 256, 1048576), ("disk_gib", 4, 65536)):
            n = g[key]
            if type(n) is not int or not low <= n <= high:
                raise ValueError("Valore non valido: " + role + "." + key)
        if g["vmid"] in ids:
            raise ValueError("VMID duplicato")
        ids.add(g["vmid"])
        if role != "homeserver":
            interface = ipaddress.IPv4Interface(g["ip"])
            gateway = ipaddress.IPv4Address(g["gateway"])
            if (interface.ip in addresses or gateway not in interface.network or
                    interface.ip == gateway or interface.network.prefixlen > 30 or
                    interface.ip in (interface.network.network_address, interface.network.broadcast_address) or
                    gateway in (interface.network.network_address, interface.network.broadcast_address)):
                raise ValueError("IP/gateway LXC non valido o duplicato")
            addresses.add(interface.ip)
    return config


def command(config, role):
    g = config["guests"][role]
    common = ["--cores", str(g["cores"]), "--memory", str(g["memory"])]
    disk = config["storage"] + ":" + str(g["disk_gib"])
    if role == "homeserver":
        return ["qm", "create", str(g["vmid"]), "--name", "homeserver",
                *common, "--cpu", "host", "--ostype", "l26", "--scsihw", "virtio-scsi-single",
                "--scsi0", disk, "--ide2", config["iso"] + ",media=cdrom",
                "--net0", "virtio,bridge=" + config["bridge"] + ",firewall=1",
                "--boot", "order=ide2;scsi0", "--agent", "enabled=1", "--onboot", "0"]
    return ["pct", "create", str(g["vmid"]), config["template"],
            "--hostname", "hs-" + role, *common, "--rootfs", disk,
            "--net0", "name=eth0,bridge=" + config["bridge"] + ",ip=" + g["ip"] +
            ",gw=" + g["gateway"] + ",firewall=1",
            "--unprivileged", "1", "--swap", "256", "--onboot", "0", "--start", "0"]


def run(*args):
    return subprocess.check_output(args, text=True, timeout=60).strip()


def preflight(config, role):
    if os.geteuid() != 0 or not Path("/etc/pve").is_dir():
        raise ValueError("Esegui --apply solo come root su un host Proxmox VE già installato")
    if platform.machine() != "x86_64":
        raise ValueError("Questa procedura è progettata per host x86_64")
    if role == "homeserver" and not Path("/dev/kvm").exists():
        raise ValueError("KVM non disponibile")
    if not Path("/sys/class/net", config["bridge"], "bridge").is_dir():
        raise ValueError("Bridge Linux non trovato")
    g = config["guests"][role]
    if role != "homeserver":
        ip = ipaddress.IPv4Interface(g["ip"]).ip
        if not any(ip in ipaddress.ip_network(n) for n in
                   ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
            raise ValueError("Sostituisci IP di esempio con IP privato RFC1918")
    media = config["iso"] if role == "homeserver" else config["template"]
    if "REPLACE-" in media:
        raise ValueError("Sostituisci ISO/template di esempio")
    if not Path(run("pvesm", "path", media)).is_file():
        raise ValueError("ISO/template non disponibile localmente")
    run("pvesm", "status", "--storage", config["storage"])
    # Verifica cluster-wide: create rifiuterà comunque eventuali collisioni sopraggiunte.
    run("pvesh", "get", "/cluster/nextid", "--vmid", str(g["vmid"]))
    mem = Path("/proc/meminfo").read_text()
    total = int(re.search(r"^MemTotal:\s+(\d+)", mem, re.M)[1]) // 1024
    if sum(x["memory"] for x in config["guests"].values()) + 2048 > total:
        raise ValueError("RAM pianificata e riserva host di 2 GiB superano la RAM fisica")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--guest", choices=ROLES)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--confirm-vmid", type=int)
    args = parser.parse_args()
    try:
        config = validate(json.loads(args.config.read_text()))
        if args.apply:
            if not args.guest or args.confirm_vmid != config["guests"][args.guest]["vmid"]:
                parser.error("--apply richiede --guest e --confirm-vmid corrispondente")
            preflight(config, args.guest)
            cmd = command(config, args.guest)
            print(shlex.join(cmd), flush=True)
            subprocess.run(cmd, check=True)
            print("Guest creato, non avviato. Verifica risorse e firewall nella GUI.")
        else:
            for role in ([args.guest] if args.guest else ROLES):
                print(shlex.join(command(config, role)))
            print("# Solo piano: nessuna modifica eseguita.")
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"ERRORE: {exc}\n")


if __name__ == "__main__":
    main()
