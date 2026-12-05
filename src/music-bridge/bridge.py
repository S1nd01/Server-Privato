"""Read-only Subsonic adapter with a fixed upstream and no TCP listener."""
import http.client
from http.server import BaseHTTPRequestHandler
import os
from pathlib import Path
import re
import socketserver
from urllib.parse import parse_qs, urlencode

SOCKET = Path("/run/music-bridge/api.sock")
ENDPOINTS = {"/ping": "ping", "/albums": "getAlbumList2"}
MAX_REPLY = 1024 * 1024


def parameters(path, body):
    if path not in ENDPOINTS:
        return None
    try:
        fields = parse_qs(body.decode("ascii"), strict_parsing=True, max_num_fields=4)
        if any(len(v) != 1 for v in fields.values()):
            return None
        values = {k: v[0] for k, v in fields.items()}
    except (ValueError, UnicodeError):
        return None
    if set(values) == {"apiKey"}:
        if not re.fullmatch(r"nds_[A-Za-z0-9]{22}", values["apiKey"]):
            return None
    elif set(values) == {"u", "t", "s"}:
        if (not 0 < len(values["u"]) <= 128 or
                not re.fullmatch(r"[a-f0-9]{32}", values["t"]) or
                not re.fullmatch(r"[a-f0-9]{32}", values["s"])):
            return None
    else:
        return None
    values.update(v="1.16.1", c="HomeServer", f="json")
    if path == "/albums":
        values.update(type="newest", size="30")
    return values


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def do_POST(self):
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding"):
                raise ValueError()
            size = int(lengths[0])
            if not 0 < size <= 4096:
                raise ValueError()
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError()
            values = parameters(self.path, body)
            if not values or self.headers.get("Content-Type") != "application/x-www-form-urlencoded":
                self.send_error(403)
                return
        except (ValueError, OSError):
            self.send_error(400)
            return
        upstream = http.client.HTTPConnection("navidrome", 4533, timeout=8)
        try:
            # Credentials in the POST body, not the URL. No redirects or arbitrary endpoints.
            upstream.request("POST", "/rest/" + ENDPOINTS[self.path],
                             body=urlencode(values),
                             headers={"Content-Type": "application/x-www-form-urlencoded",
                                      "User-Agent": "HomeServer/1.0"})
            response = upstream.getresponse()
            data = response.read(MAX_REPLY + 1)
            if response.status != 200 or len(data) > MAX_REPLY:
                raise ValueError()
        except (OSError, ValueError, http.client.HTTPException):
            self.send_error(502)
            return
        finally:
            upstream.close()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Server(socketserver.UnixStreamServer):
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
