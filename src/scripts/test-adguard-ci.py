#!/usr/bin/env python3
"""Solo su runner CI effimero: inizializza AdGuard e prova DNS senza resolver pubblici."""
import base64
import json
import secrets
import socket
import socketserver
import struct
import threading
import time
import urllib.error
import urllib.request

ADDRESS = "192.0.2.123"
GATEWAY = "10.89.53.1"
WEB = "http://127.0.0.1:8054/control"
PASSWORD = "Aa1!" + secrets.token_urlsafe(24)
AUTH = "Basic " + base64.b64encode(("ci-admin:" + PASSWORD).encode()).decode()


class Upstream(socketserver.BaseRequestHandler):
    def handle(self):
        packet, sock = self.request
        if len(packet) < 17:
            return
        pos = 12
        while pos < len(packet) and packet[pos]:
            pos += 1 + packet[pos]
        pos += 1
        if pos + 4 > len(packet):
            return
        kind, klass = struct.unpack_from("!HH", packet, pos)
        answer = b""
        if kind == 1 and klass == 1:
            answer = struct.pack("!HHHIH", 0xC00C, 1, 1, 30, 4) + socket.inet_aton(ADDRESS)
        header = packet[:2] + struct.pack("!HHHHH", 0x8180, 1, bool(answer), 0, 0)
        sock.sendto(header + packet[12:pos + 4] + answer, self.client_address)


def api(path, body=None, auth=True):
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = AUTH
    request = urllib.request.Request(WEB + path,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def receive(sock, size):
    parts = bytearray()
    while len(parts) < size:
        chunk = sock.recv(size - len(parts))
        if not chunk:
            raise RuntimeError("Risposta DNS TCP incompleta")
        parts.extend(chunk)
    return bytes(parts)


def query(name, tcp=False):
    txid = secrets.randbelow(65536)
    qname = b"".join(bytes([len(part)]) + part.encode("ascii") for part in name.split(".")) + b"\0"
    packet = struct.pack("!HHHHHH", txid, 0x0100, 1, 0, 0, 0) + qname + struct.pack("!HH", 1, 1)
    if tcp:
        with socket.create_connection(("127.0.0.1", 1053), timeout=5) as sock:
            sock.sendall(struct.pack("!H", len(packet)) + packet)
            data = receive(sock, struct.unpack("!H", receive(sock, 2))[0])
    else:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(5)
            sock.connect(("127.0.0.1", 1053))
            sock.send(packet)
            data = sock.recv(4096)
    ident, flags, _, answers, _, _ = struct.unpack_from("!HHHHHH", data)
    assert ident == txid and flags & 0x8000, "Risposta DNS non valida"
    return flags & 15, answers, data


def main():
    with socketserver.UDPServer((GATEWAY, 5335), Upstream) as upstream:
        threading.Thread(target=upstream.serve_forever, daemon=True).start()
        try:
            api("/install/configure", {
                "dns": {"ip": "0.0.0.0", "port": 53},
                "web": {"ip": "0.0.0.0", "port": 3000},
                "username": "ci-admin", "password": PASSWORD,
            }, auth=False)
            for _ in range(20):
                try:
                    api("/status")
                    break
                except (urllib.error.URLError, OSError):
                    time.sleep(1)
            else:
                raise RuntimeError("AdGuard non pronto dopo l'installazione")
            api("/dns_config", {"upstream_dns": [GATEWAY + ":5335"], "fallback_dns": [],
                                "blocking_mode": "nxdomain", "protection_enabled": True})
            api("/filtering/config", {"enabled": True})
            api("/filtering/set_rules", {"rules": ["||blocked.example.com^"]})
            for tcp in (False, True):
                code, count, data = query("allowed.example.com", tcp)
                assert code == 0 and count > 0 and socket.inet_aton(ADDRESS) in data, "DNS consentito fallito"
            for _ in range(15):
                if query("blocked.example.com")[0] == 3:
                    break
                time.sleep(1)
            else:
                raise AssertionError("Regola di blocco non applicata")
            assert query("blocked.example.com", True)[0] == 3, "Blocco DNS TCP fallito"
            print("OK: risoluzione e blocco DNS reali via UDP e TCP")
        finally:
            upstream.shutdown()


if __name__ == "__main__":
    main()
