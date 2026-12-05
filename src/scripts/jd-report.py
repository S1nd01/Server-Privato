#!/usr/bin/env python3
"""Optional, one-shot, read-only MyJDownloader report for an authorized device."""
import argparse
import getpass
import json
import re
import sys
import warnings
from datetime import datetime, timezone

LIMIT = 50
MAX_NUMBER = 2**53 - 1
AVAILABILITY = {"ONLINE", "OFFLINE", "UNKNOWN", "TEMP_UNKNOWN"}


def text(value, limit=200):
    if not isinstance(value, str):
        return ""
    return "".join(c for c in value if c.isprintable())[:limit]


def filename(value):
    # Display only a name, never a path or a raw URL.
    if not isinstance(value, str) or "://" in value:
        return ""
    return text(value.replace(chr(92), "/").rsplit("/", 1)[-1])


def host(value):
    if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9.-]{1,253}", value):
        return value.lower()
    return ""


def number(value):
    return value if type(value) is int and 0 <= value <= MAX_NUMBER else None


def availability(value):
    return value if isinstance(value, str) and value in AVAILABILITY else "UNKNOWN"


def download_state(row):
    if row.get("finished") is True:
        return "finished"
    if row.get("running") is True:
        return "running"
    if row.get("skipped") is True:
        return "skipped"
    if row.get("enabled") is False:
        return "disabled"
    return "waiting" if row.get("running") is False else "unknown"


def read_rows(result):
    if not isinstance(result, list) or not all(isinstance(row, dict) for row in result[:LIMIT+1]):
        raise ValueError("Invalid response")
    return result[:LIMIT], len(result) > LIMIT


def collect(device):
    # No generic endpoint, user URL, plugin configuration, queue mutation or passwords.
    crawled, more_crawled = read_rows(device.linkgrabber.query_links([{
        "maxResults": LIMIT+1, "startAt": 0, "availability": True,
        "host": True, "bytesTotal": True, "url": False, "password": False,
    }]))
    downloads, more_downloads = read_rows(device.downloads.query_links([{
        "maxResults": LIMIT+1, "startAt": 0, "bytesLoaded": True,
        "bytesTotal": True, "speed": True, "running": True, "finished": True,
        "enabled": True, "skipped": True, "host": True, "url": False, "password": False,
    }]))
    return {
        "schema": "hs-jd-report-v1",
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "linkgrabber_truncated": more_crawled,
        "downloads_truncated": more_downloads,
        "linkgrabber": [{"name": filename(r.get("name")), "host": host(r.get("host")),
                         "availability": availability(r.get("availability")),
                         "total": number(r.get("bytesTotal"))} for r in crawled],
        "downloads": [{"name": filename(r.get("name")), "host": host(r.get("host")),
                       "state": download_state(r), "total": number(r.get("bytesTotal")),
                       "loaded": number(r.get("bytesLoaded")), "speed": number(r.get("speed"))}
                      for r in downloads],
    }


def select_device(client, name):
    matches = [r for r in client.list_devices() if r.get("name") == name and r.get("type") == "jd"]
    if len(matches) != 1:
        raise ValueError("Device missing or ambiguous")
    device = client.get_device(device_id=matches[0]["id"])
    # Use the authenticated official service only; don't follow device LAN hints.
    device.disable_direct_connection()
    return device


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, help="Nome esatto del dispositivo MyJDownloader")
    parser.add_argument("--allow-myjd", action="store_true", help="Autorizza il servizio esterno MyJDownloader")
    args = parser.parse_args()
    if not args.allow_myjd:
        parser.error("Serve consenso esplicito al servizio esterno --allow-myjd")
    if not sys.stdin.isatty():
        parser.error("Usare un terminale interattivo per le credenziali")
    try:
        from myjdapi import Myjdapi
    except ImportError:
        print("Client mancante: installare myjdapi==1.1.11 nel venv dedicato.", file=sys.stderr)
        return 2
    client = Myjdapi()
    client.set_app_key("https://github.com/S1nd01/Server-Privato")
    result = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            email = getpass.getpass("Email MyJDownloader: ")
            password = getpass.getpass("Password MyJDownloader: ")
        try:
            client.connect(email, password)
        finally:
            del email, password
        result = collect(select_device(client, args.device))
    except (Exception, KeyboardInterrupt):
        # Exception messages from remote clients may contain tokens or private URLs.
        print("Report non disponibile: verificare account, dispositivo e connessione.", file=sys.stderr)
    finally:
        try:
            if client.is_connected():
                client.disconnect()
        except Exception:
            print("Chiusura della sessione non confermata.", file=sys.stderr)
            result = None
    if result is None:
        return 1
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
