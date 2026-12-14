"""Exercise the API only with a disposable account and a generated PNG."""
import datetime
import http.client
import json
import os
from pathlib import Path
import struct
import sys
import time
import uuid
import zlib

PORT = int(os.environ["HOST_PILOT_IMMICH_PORT"])
AUTH = {"email": "immich-pilot@example.invalid", "password": os.environ["IMMICH_TEST_PASSWORD"]}


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


IMAGE = (
    b"\x89PNG\r\n\x1a\n"
    + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 24, 24, 8, 2, 0, 0, 0))
    + png_chunk(b"IDAT", zlib.compress((b"\0" + b"\xC3\x54\x80" * 24) * 24))
    + png_chunk(b"IEND", b"")
)


def request(method, path, body=None, token=None, content="application/json"):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=6)
    headers = {"Content-Type": content}
    if token:
        headers["Authorization"] = "Bearer " + token
    if isinstance(body, dict):
        body = json.dumps(body)
    try:
        conn.request(method, "/api" + path, body, headers)
        res = conn.getresponse()
        return res.status, res.read()
    finally:
        conn.close()


def wait_for_immich():
    for _ in range(90):
        try:
            status, data = request("GET", "/server/ping")
            if status == 200 and json.loads(data).get("res") == "pong":
                return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError("Immich API did not become ready")


def checked(method, path, expected, **kwargs):
    status, data = request(method, path, **kwargs)
    if status not in expected:
        detail = data[:300] if path.startswith("/assets") else b""
        raise RuntimeError(f"{method} {path}: HTTP {status}, expected {expected}: {detail!r}")
    return data


def login():
    return json.loads(checked("POST", "/auth/login", (200, 201), body=AUTH))["accessToken"]


def upload(token):
    boundary = uuid.uuid4().hex
    date = datetime.datetime.now(datetime.timezone.utc).isoformat()
    def field(name, value):
        return f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
    body = field("fileCreatedAt", date) + field("fileModifiedAt", date)
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="assetData"; filename="pilot.png"\r\n'
             "Content-Type: image/png\r\n\r\n").encode() + IMAGE + f"\r\n--{boundary}--\r\n".encode()
    data = checked("POST", "/assets", (201,), body=body, token=token,
                   content=f"multipart/form-data; boundary={boundary}")
    return str(uuid.UUID(json.loads(data)["id"]))


wait_for_immich()
mode, result_path = sys.argv[1:]
result = Path(result_path)
if mode == "seed":
    checked("POST", "/auth/admin-sign-up", (200, 201), body={**AUTH, "name": "Pilot tester"})
    token = login()
    asset = upload(token)
    result.write_text(asset, encoding="utf-8")
    print("Immich: account fittizio e upload reale riusciti.")
elif mode == "verify":
    token = login()
    asset = str(uuid.UUID(result.read_text(encoding="utf-8")))
    assert checked("GET", f"/assets/{asset}/original", (200,), token=token) == IMAGE
    print("Immich: dopo ricreazione dell'host la foto e il database sono intatti.")
else:
    raise SystemExit("Expected seed or verify")
