"""Disposable bounded DNS fixture; never launch on the real host."""
import socket
import socketserver
import struct
import sys
from threading import Thread

ADDRESS = "10.89.16.30"
REPLY = socket.inet_aton("192.0.2.53")
QNAME = b"\x03dns\x07fixture\x04test\x00"
QUESTION = QNAME + b"\x00\x01\x00\x01"
QUERY = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + QUESTION


def respond(query):
    if query[12:] != QUESTION:
        raise ValueError("unexpected test question")
    return (query[:2] + b"\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00" + QUESTION
            + b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x05\x00\x04" + REPLY)


class UDP(socketserver.BaseRequestHandler):
    def handle(self):
        query, conn = self.request
        conn.sendto(respond(query), self.client_address)


class TCP(socketserver.StreamRequestHandler):
    def handle(self):
        size, = struct.unpack("!H", self.rfile.read(2))
        result = respond(self.rfile.read(size))
        self.wfile.write(struct.pack("!H", len(result)) + result)


def client():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.settimeout(2)
        udp.connect((ADDRESS, 53))
        udp.send(QUERY)
        assert udp.recv(512) == respond(QUERY)
    with socket.create_connection((ADDRESS, 53), 2) as tcp:
        tcp.sendall(struct.pack("!H", len(QUERY)) + QUERY)
        with tcp.makefile("rb") as f:
            size, = struct.unpack("!H", f.read(2))
            assert f.read(size) == respond(QUERY)
    print("DNS UDP and TCP pass from a peer attached to tools only.")


if sys.argv[1:] == ["serve"]:
    udp = socketserver.UDPServer(("0.0.0.0", 53), UDP)
    Thread(target=udp.serve_forever, daemon=True).start()
    with socketserver.TCPServer(("0.0.0.0", 53), TCP) as tcp:
        tcp.serve_forever()
elif sys.argv[1:] == ["client"]:
    client()
else:
    raise SystemExit("fixture mode missing")
