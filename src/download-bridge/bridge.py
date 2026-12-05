"""Relay HTTP a destinazione fissa, raggiungibile soltanto via socket Unix.

Non monta il socket Docker. Nessun listener TCP, nessun accesso ai file scaricati,
nessuna configurazione di URL/host dall'utente. Il backend conserva le credenziali.
"""
import http.client
from http.server import BaseHTTPRequestHandler
import os
import re
from pathlib import Path
import socketserver
from urllib.parse import urlsplit, parse_qs

SOCKET = Path("/run/download-bridge/api.sock")
MAX_BODY = 16384
MAX_RESPONSE = 4 * 1024 * 1024
ORIGIN = "http://qbittorrent:8080"
GET = {"/api/v2/app/version", "/api/v2/torrents/info", "/api/v2/torrents/categories"}
POST = {"/api/v2/auth/login", "/api/v2/torrents/add", "/api/v2/torrents/start",
        "/api/v2/torrents/stop", "/api/v2/torrents/delete"}


def permitted(method, target):
    parsed = urlsplit(target)
    if parsed.scheme or parsed.netloc or parsed.fragment or not target.startswith("/api/v2/"):
        return False
    if method == "POST":
        return parsed.path in POST and not parsed.query
    if method != "GET" or parsed.path not in GET:
        return False
    if not parsed.query:
        return True
    if parsed.path != "/api/v2/torrents/info":
        return False
    try:
        args = parse_qs(parsed.query, strict_parsing=True, max_num_fields=2)
    except ValueError:
        return False
    return (args == {"category": ["hs-personal"]}
            or (set(args) == {"hashes"} and len(args["hashes"]) == 1
                and re.fullmatch(r"[0-9a-f]{40}", args["hashes"][0]) is not None))


def permitted_form(target, body):
    """Seconda barriera: niente download URL, selettori globali o deleteFiles=true."""
    try:
        fields = parse_qs(body.decode("ascii"), strict_parsing=True,
                          keep_blank_values=True, max_num_fields=12)
        if any(len(v) != 1 for v in fields.values()):
            return False
        args = {k: v[0] for k, v in fields.items()}
    except (ValueError, UnicodeError, AttributeError):
        return False
    if target == "/api/v2/auth/login":
        return set(args) == {"username", "password"} and all(0 < len(v) <= 512 for v in args.values())
    if target == "/api/v2/torrents/add":
        expected = {"category": "hs-personal", "savepath": "/media/downloads/hs-personal",
                    "autoTMM": "false", "stopped": "true", "paused": "true", "useDownloadPath": "false"}
        uri = args.pop("urls", "")
        return args == expected and re.fullmatch(r"magnet:\?xt=urn:btih:[0-9a-f]{40}", uri) is not None
    if target == "/api/v2/torrents/delete":
        return args.pop("deleteFiles", None) == "false" and set(args) == {"hashes"} and re.fullmatch(r"[0-9a-f]{40}", args["hashes"]) is not None
    return set(args) == {"hashes"} and re.fullmatch(r"[0-9a-f]{40}", args["hashes"]) is not None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *_):
        pass  # non registrare credenziali, cookie o query

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def do_GET(self):
        self.relay()

    def do_POST(self):
        self.relay()

    def relay(self):
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if self.headers.get("Transfer-Encoding") or len(lengths) > 1:
                raise ValueError()
            size = int(lengths[0]) if lengths else 0
            if not 0 <= size <= MAX_BODY or (self.command == "GET" and size):
                raise ValueError()
            if self.command == "POST" and self.headers.get("Content-Type") != "application/x-www-form-urlencoded":
                raise ValueError()
            body = self.rfile.read(size) if size else None
            if size and len(body) != size:
                raise ValueError()
            # Consuma il corpo limitato prima di rifiutare, evitando il reset
            # del socket Unix mentre il client sta ancora scrivendo.
            if not permitted(self.command, self.path) or (self.command == "POST" and not permitted_form(self.path, body)):
                self.send_error(403)
                return
        except (ValueError, OSError):
            self.send_error(400)
            return
        headers = {"Host": "qbittorrent:8080", "Origin": ORIGIN, "Referer": ORIGIN + "/"}
        if self.command == "POST":
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        cookie = self.headers.get("Cookie")
        if cookie:
            headers["Cookie"] = cookie
        connection = http.client.HTTPConnection("qbittorrent", 8080, timeout=10)
        try:
            connection.request(self.command, self.path, body=body, headers=headers)
            response = connection.getresponse()
            data = response.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE or 300 <= response.status < 400:
                raise ValueError()
            self.send_response(response.status)
            self.send_header("Content-Type", response.getheader("Content-Type", "text/plain"))
            for key, value in response.getheaders():
                if key.lower() == "set-cookie":
                    self.send_header("Set-Cookie", value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (OSError, ValueError, http.client.HTTPException):
            # Nessun dettaglio di rete o credenziali nell'errore.
            self.close_connection = True
            try:
                self.send_error(502)
            except OSError:
                pass
        finally:
            connection.close()


class Server(socketserver.UnixStreamServer):
    # BaseHTTPRequestHandler assume un indirizzo IP per i log; questi sono disabilitati.
    request_queue_size = 8


def main():
    os.umask(0o077)
    if SOCKET.exists():
        if not SOCKET.is_socket():
            raise RuntimeError("Percorso socket non valido")
        SOCKET.unlink()
    with Server(str(SOCKET), Handler) as server:
        SOCKET.chmod(0o600)
        server.serve_forever()


if __name__ == "__main__":
    main()
