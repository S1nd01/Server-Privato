"""Separate fixed read-only relays for Immich and Jellyfin.

A GET on the private Unix socket carries a key in a header; only fixed GETs
are sent upstream. No file paths, query strings or URLs from the browser.
"""
import http.client
from http.server import BaseHTTPRequestHandler
import os
from pathlib import Path
import re
import socketserver
import sys

CONFIG = {
    "photos": ("immich_server", 2283, "x-api-key", {
        "/counts": "/api/assets/statistics",
        "/recent": "/api/albums",
    }),
    "media": ("jellyfin", 8096, "X-Emby-Token", {
        "/counts": "/Items/Counts",
        "/recent": "/Items?Recursive=true&IncludeItemTypes=Movie,Series&SortBy=DateCreated&SortOrder=Descending&Limit=20&EnableImages=false&EnableUserData=false",
    }),
}
KEY = re.compile(r"[A-Za-z0-9_+./=-]{16,256}")
MAX_REPLY = 4 * 1024 * 1024


def allowed(mode, path, key):
    return mode in CONFIG and path in CONFIG[mode][3] and KEY.fullmatch(key or "") is not None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def do_GET(self):
        keys = self.headers.get_all("X-Library-Key", [])
        if (len(keys) != 1 or self.headers.get("Transfer-Encoding")
                or self.headers.get("Content-Length", "0") != "0"
                or not allowed(self.server.mode, self.path, keys[0])):
            self.send_error(403)
            return
        host, port, header, paths = CONFIG[self.server.mode]
        upstream = http.client.HTTPConnection(host, port, timeout=8)
        headers = {"Accept": "application/json", header: keys[0]}
        if self.server.mode == "media":
            headers["Authorization"] = ('MediaBrowser Client="HomeServer", Device="Core", '
                                        'DeviceId="homeserver-core", Version="1.0", Token="' + keys[0] + '"')
        try:
            upstream.request("GET", paths[self.path], headers=headers)
            response = upstream.getresponse()
            status = response.status
            if status == 200:
                data = response.read(MAX_REPLY + 1)
                if len(data) > MAX_REPLY:
                    raise ValueError()
            else:
                data = b"{}"
                status = status if status in {401, 403, 404} else 502
        except (OSError, ValueError, http.client.HTTPException):
            self.send_error(502)
            return
        finally:
            upstream.close()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Server(socketserver.UnixStreamServer):
    request_queue_size = 8

    def __init__(self, path, handler, mode):
        if mode not in CONFIG:
            raise ValueError("Invalid mode")
        self.mode = mode
        super().__init__(path, handler)


def main():
    mode, = sys.argv[1:]
    if mode not in CONFIG:
        raise SystemExit("Invalid mode")
    path = Path("/run/" + mode + "-bridge/api.sock")
    os.umask(0o077)
    if path.exists():
        if not path.is_socket():
            raise RuntimeError("Percorso socket non valido")
        path.unlink()
    with Server(str(path), Handler, mode) as server:
        path.chmod(0o600)
        server.serve_forever()


if __name__ == "__main__":
    main()
