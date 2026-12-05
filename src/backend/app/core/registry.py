"""Registro statico e verificabile dei moduli del primo pilota.

Gli ordini sono espliciti: dipendenze prima in avvio, ordine inverso in arresto.
Non accettiamo nomi, immagini, mount o comandi Docker dall'utente.
"""
from dataclasses import dataclass

from ..services import SERVICES


@dataclass(frozen=True)
class Module:
    name: str
    groups: tuple[str, ...]
    containers: tuple[str, ...]
    optional: frozenset[str] = frozenset()


def module(name, groups, order=None):
    names = tuple(n for group in groups for n in SERVICES[group]["containers"])
    optional = frozenset(n for group in groups for n in SERVICES[group].get("optional", ()))
    if order is not None:
        if len(order) != len(names) or set(order) != set(names):
            raise ValueError("Ordine dei container incompleto")
        names = tuple(order)
    return Module(name, tuple(groups), names, optional)


MODULES = {
    "download": module("Download automatici", ("download",)),
    "photos": module("Foto e riconoscimento", ("immich", "immich-ml"),
                     ("immich_postgres", "immich_redis", "immich_machine_learning", "immich_server")),
    "media": module("Film e serie", ("jellyfin", "seerr", "maintainerr")),
    "plex": module("Plex", ("plex",)),
    "gaming": module("Gaming (RomM)", ("romm",)),
    "files": module("Scambio file", ("scambio",)),
    "conversion": module("Conversione file", ("convertx",)),
    "compression": module("Compressione video", ("compressione",)),
}

MANAGED_GROUPS = frozenset(g for m in MODULES.values() for g in m.groups)
MANAGED_NAMES = frozenset(n for m in MODULES.values() for n in m.containers)
# Servizi esclusi dalla commutazione: DNS, accesso, credenziali, sincronizzazione,
# monitoraggio e manutenzione. Non diventano implicitamente dipendenze avviate.
UNMANAGED_GROUPS = frozenset(SERVICES) - MANAGED_GROUPS

if len(MANAGED_NAMES) != sum(len(m.containers) for m in MODULES.values()):
    raise ValueError("Un container non può appartenere a due moduli esclusivi")
