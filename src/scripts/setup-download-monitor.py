#!/usr/bin/env python3
"""Configure the download monitor without exposing credentials in shell history."""
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile


def compose(*args, **kwargs):
    return subprocess.run(["docker", "compose", "exec", "-T", "ntfy", *args], check=True, text=True, **kwargs)


def main():
    if os.getuid() == 0:
        raise SystemExit("Esegui senza sudo, con l'utente che possiede data/.")
    root = Path(__file__).resolve().parents[2]
    os.chdir(root)
    env = dict(line.split("=", 1) for line in (root / ".env").read_text().splitlines() if re.match(r"^[A-Z][A-Z0-9_]*=", line))
    data = Path(env.get("DATA_DIR") or str(root / "data"))
    folder = data / "download-monitor" / "config"
    if not data.is_dir() or not folder.is_dir():
        raise SystemExit("Esegui prima ./src/scripts/sync-env.sh.")
    topic = (env.get("TELEGRAM_NTFY_TOPIC") or "homeserver").split(",")[0].strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", topic):
        raise SystemExit("Argomento ntfy non valido.")
    user = input("Utente qBittorrent [admin]: ").strip() or "admin"
    password = getpass.getpass("Password qBittorrent: ")
    if not password:
        raise SystemExit("Password obbligatoria.")
    names = input("Includere il nome del download nei messaggi Telegram? [s/N]: ").lower().strip() == "s"
    print("Configurazione dell'utente ntfy dedicato download-monitor (sola scrittura).")
    # Account dedicato, riutilizzato se esiste. Non tocca gli altri account o il ponte Telegram.
    listing = compose("ntfy", "user", "list", capture_output=True)
    if not re.search(r"(?m)^\s*-?\s*(?:user\s+)?download-monitor\b", listing.stdout + listing.stderr):
        result = subprocess.run(["docker", "compose", "exec", "-T", "ntfy", "sh", "-c",
                                 'NTFY_PASSWORD="$(cat)" exec ntfy user add --role=user download-monitor'],
                                input=secrets.token_hex(24), text=True, capture_output=True)
        if result.returncode:
            # In case the list format changes, an existing user may still be present.
            print("Utente non creato: verifico i permessi dell'account esistente.")
    compose("ntfy", "access", "download-monitor", topic, "write-only", stdout=subprocess.DEVNULL)
    out = compose("ntfy", "token", "add", "download-monitor", capture_output=True)
    token = re.search(r"tk_[A-Za-z0-9]+", out.stdout + out.stderr)
    if not token:
        raise SystemExit("Impossibile leggere il token ntfy.")
    folder.chmod(0o700)
    # tempfile creates a private file; replace atomically so the monitor cannot see partial credentials.
    fd, temp = tempfile.mkstemp(prefix=".credentials-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump({"username": user, "password": password, "ntfy_token": token.group(0), "include_names": names}, file)
        os.replace(temp, folder / "credentials.json")
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    print("Credenziali salvate. Il monitor le rileva automaticamente; avvialo con docker compose up -d download-monitor.")
    print("Se il ponte Telegram non è configurato, esegui ./src/scripts/telegram-setup.sh.")


if __name__ == "__main__":
    main()
