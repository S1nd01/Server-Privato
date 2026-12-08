"""Metadata-only Unix RPC. Il backend non monta né legge i dati degli altri servizi."""
import json
import logging
import os
import socket
import socketserver
import stat
import time
from contextlib import ExitStack

from fastapi import HTTPException

SOCKET = "/probe/metadata.sock"
MAX_RESPONSE = 256 * 1024
log = logging.getLogger(__name__)


def configured():
    return bool(os.environ.get("DATA_PROBE_SOCKET"))


def request(op, path=None):
    """Nessun fallback al filesystem del backend se il probe è indisponibile."""
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(8)
            sock.connect(path or os.environ["DATA_PROBE_SOCKET"])
            sock.sendall((op + "\n").encode("ascii"))
            with sock.makefile("rb") as stream:
                raw = stream.readline(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE or not raw.endswith(b"\n"):
            raise ValueError("risposta incompleta")
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError("probe: richiesta rifiutata")
        return result["data"]
    except (OSError, ValueError, KeyError) as exc:
        raise HTTPException(503, "Controllo metadati non disponibile: verifica data-probe") from exc


def _downloads_status(root):
    """Fixed snapshot path; reject symlinks, special files and oversized data."""
    try:
        with ExitStack() as stack:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            fd = os.open(root, flags)
            stack.callback(os.close, fd)
            for part in ("download-monitor", "state"):
                fd = os.open(part, flags, dir_fd=fd)
                stack.callback(os.close, fd)
            raw = os.open("status.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            stack.callback(os.close, raw)
            if not stat.S_ISREG(os.fstat(raw).st_mode):
                raise ValueError("not a regular file")
            with os.fdopen(raw, "rb", closefd=False) as file:
                body = file.read(1024 * 1024 + 1)
            if len(body) > 1024 * 1024:
                raise ValueError("snapshot too large")
            data = json.loads(body)
            if not isinstance(data, dict) or data.get("status") not in {"ready", "not_configured", "unavailable"}:
                raise ValueError("invalid snapshot")
            updated = data.get("updated_at")
            if not isinstance(updated, (int, float)) or not 0 <= time.time() - updated < 240:
                return {"status": "stale", "notifications": "unknown"}
            # Expose only known snapshot fields, never caller-selected paths.
            result = {k: v for k, v in data.items() if k in {
                "status", "notifications", "updated_at", "pending_notifications",
                "downloads", "recent", "active_count", "total_speed",
            }}
            for key, limit in (("downloads", 200), ("recent", 10)):
                rows = result.get(key, [])
                if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                    raise ValueError("invalid transfer list")
                result[key] = rows[:limit]
            while len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode()) > MAX_RESPONSE - 128:
                if not result["downloads"]:
                    raise ValueError("snapshot too large")
                result["downloads"].pop()
            return result
    except FileNotFoundError:
        return {"status": "not_configured", "notifications": "not_configured"}
    except (OSError, ValueError):
        return {"status": "unavailable", "notifications": "unknown"}


def dispatch(op):
    # Operazioni fisse, nessun percorso o argomento del chiamante.
    if op == "ping":
        return True
    from . import backup, stats
    if op == "downloads":
        return _downloads_status(backup.LOCAL_DATA)
    cfg = backup._cfg()
    if op == "backup-problems":
        return backup._problems(cfg)
    if op == "backup-disk":
        return backup._disk_info(cfg)
    if op == "backup-initialized":
        return backup._initialized(cfg)
    if op == "backup-sources":
        return backup._existing_sources()
    if op == "backup-photos":
        return backup._photos_present()
    if op == "backup-last":
        dt = backup._repo_last_backup(cfg)
        return dt.isoformat() if dt else None
    if op == "immich-warnings":
        return backup._immich_dump_warnings()
    if op == "disks":
        return stats._disks()
    if op == "setup":
        return stats._setup()
    raise ValueError("operazione non ammessa")


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        try:
            raw = self.rfile.readline(65)
            if not raw.endswith(b"\n") or len(raw) > 64:
                raise ValueError("richiesta non valida")
            op = raw[:-1].decode("ascii")
            result = {"ok": True, "data": dispatch(op)}
        except Exception:
            # Non restituire errori, percorsi arbitrari o dati di eccezioni al client.
            result = {"ok": False}
        try:
            payload = json.dumps(result, ensure_ascii=False, allow_nan=False).encode() + b"\n"
            if len(payload) <= MAX_RESPONSE:
                self.wfile.write(payload)
        except OSError:
            pass


def serve():
    if configured():
        raise SystemExit("DATA_PROBE_SOCKET non deve essere impostato nel server probe")
    if os.path.lexists(SOCKET):
        if not stat.S_ISSOCK(os.lstat(SOCKET).st_mode):
            raise SystemExit("Il percorso probe non è un socket")
        os.unlink(SOCKET)
    old_umask = os.umask(0o177)
    try:
        server = socketserver.UnixStreamServer(SOCKET, Handler)
    finally:
        os.umask(old_umask)
    with server:
        server.serve_forever()


if __name__ == "__main__":
    serve()
