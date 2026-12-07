#!/usr/bin/env python3
"""docker-gate: filtro per il socket Docker, riservato al backend del pannello.

Perche' esiste: il backend deve (1) elencare, avviare, fermare e riavviare i container del pannello, (2) leggerne le statistiche,
(3) eseguire due comandi fissi dentro vaultwarden e tailscale e (4) lanciare il container "restic_job" per i backup. Un proxy
che filtra solo per percorso (tecnativa/docker-socket-proxy) non basta: per (4) dovrebbe lasciar passare `POST /containers/create`,
e chi puo' creare un container qualsiasi puo' montare `/` e diventare root sul computer. Questo filtro, invece, guarda anche
il CORPO delle richieste e decide caso per caso:

  * avvio/arresto/riavvio, statistiche, log: solo sui container elencati in GATE_CONTAINERS (e sul job di backup);
  * creazione di container: solo l'immagine di Restic, solo i montaggi previsti (percorsi presi dalle variabili d'ambiente),
    niente privilegi, niente rete diversa da quella di serie, niente comandi diversi da quelli di Restic;
  * exec: solo i comandi fissi di EXEC_RULES, solo nei container previsti; vale anche per l'avvio dell'exec gia' creato
    (lo si riconosce interrogando Docker, non fidandosi del chiamante);
  * tutto il resto (immagini, volumi, reti, eventi, swarm, build, ...) e' rifiutato con 403.

Le risposte inspect sono filtrate: non restituiscono le variabili d'ambiente o i bind. Log e metadati possono comunque
contenere informazioni sensibili. La modalità MONITOR_SOCKET espone una API di sola lettura per Beszel.

Solo libreria standard. Configurazione tramite variabili d'ambiente (vedi Config).
"""
from __future__ import annotations

import http.client
import json
import os
import re
import select
import socket
import socketserver
import sys
import threading
import stat
from urllib.parse import parse_qs, urlsplit

HEX_ID = re.compile(r"[0-9a-f]{12,64}")
VERSION_PREFIX = re.compile(r"^/v\d+(\.\d+)?(?=/)")
NAME_OK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")

JOB_NAME = "restic_job"
JOB_LABEL = "hs.restic"
GATE_LABEL = "hs.gate"   # lo aggiunge il filtro a ogni container che crea: cosi' riconosce i "suoi" anche senza nome (es. snapshots)
# Contratto con backup.py: nessuna opzione arbitraria o percorso fornito dal client.
BACKUP_SOURCES = ["vaultwarden","immich/upload","pihole","jellyfin/config","seerr/config","radarr/config","sonarr/config","prowlarr/config","qbittorrent/config","recyclarr/config","maintainerr","bazarr/config","kuma","ntfy","beszel/data","unmanic/config","panel","tailscale","syncthing","romm/assets","romm/config","copyparty/cfg"]
BACKUP_EXCLUDES = ["ntfy/cache.db*","seerr/config/logs","radarr/config/logs","radarr/config/MediaCover","sonarr/config/logs","sonarr/config/MediaCover","prowlarr/config/logs","qbittorrent/config/qBittorrent/logs","immich/upload/thumbs","immich/upload/encoded-video","vaultwarden/icon_cache","vaultwarden/tmp","jellyfin/config/log","maintainerr/logs","syncthing/config/index-*"]
BACKUP_PREFIX = ["-r", "/repo", "backup", "--host", "homeserver", "--tag", "homeserver", "--exclude-caches", "--read-concurrency", "2"]
FORGET_PREFIX = ["-r", "/repo", "forget", "--prune", "--host", "homeserver", "--tag", "homeserver", "--group-by", "host", "--keep-last"]


def valid_restic_command(cmd):
    if not isinstance(cmd, list) or not all(isinstance(x, str) for x in cmd):
        return False
    if cmd in (["-r", "/repo", "init"], ["-r", "/repo", "check"],
               ["-r", "/repo", "check", "--read-data"],
               ["-r", "/repo", "snapshots", "--json", "--host", "homeserver"]):
        return True
    if cmd[:-1] == FORGET_PREFIX:
        return bool(re.fullmatch(r"[1-9][0-9]{0,3}", cmd[-1])) and int(cmd[-1]) >= 7
    prefix = BACKUP_PREFIX + [x for e in BACKUP_EXCLUDES for x in ("--exclude", "/source/" + e)]
    if cmd[:len(prefix)] != prefix:
        return False
    paths = cmd[len(prefix):]
    allowed = {"/source/" + p for p in BACKUP_SOURCES} | {"/photos"}
    return bool(paths) and len(paths) == len(set(paths)) and set(paths) <= allowed

CREATE_ENV_KEYS = {"RESTIC_PASSWORD_FILE", "RESTIC_CACHE_DIR", "TZ", "GOMAXPROCS"}
CREATE_LABEL_KEYS = {JOB_LABEL, "hs.kind"}
# Chiavi del corpo di creazione che devono essere vuote (nulle, false, stringa o struttura vuota)
CREATE_MUST_BE_EMPTY = (
    "Hostname", "Domainname", "ExposedPorts", "User", "Tty", "OpenStdin", "StdinOnce", "AttachStdin", "Entrypoint",
    "WorkingDir", "NetworkDisabled", "NetworkingConfig", "MacAddress", "StopSignal", "Healthcheck", "StopTimeout", "Runtime",
)
CREATE_KNOWN = set(CREATE_MUST_BE_EMPTY) | {"AttachStdout", "AttachStderr", "Env", "Cmd", "Image", "Volumes", "HostConfig", "Labels"}
HOSTCONFIG_KNOWN = {"NetworkMode", "Binds", "CpuShares"}
EXEC_KNOWN = {"Container", "User", "Privileged", "Tty", "AttachStdin", "AttachStdout", "AttachStderr", "Cmd", "Env", "detachKeys"}
EXEC_START_KNOWN = {"Detach", "Tty", "ConsoleSize"}
MAX_BODY = 64 * 1024


class Deny(Exception):
    """Richiesta non permessa: il messaggio finisce nella risposta 403 e nel log."""


def _empty(v) -> bool:
    return v in (None, False, "", [], {}, 0)


class Config:
    def __init__(self, env=os.environ):
        self.upstream = env.get("UPSTREAM", "/var/run/docker.sock")
        self.port = int(env.get("LISTEN_PORT", "2375"))
        self.panel = {n.strip() for n in env.get("GATE_CONTAINERS", "").split(",") if n.strip()}
        for n in self.panel:
            if not NAME_OK.fullmatch(n) or HEX_ID.fullmatch(n):
                raise SystemExit(f"GATE_CONTAINERS: nome non valido: {n!r}")
        self.image = env.get("RESTIC_IMAGE") or "restic/restic@sha256:c907f4b76cf63e41517573a37b0319ff78b83db524aac3401a1cf54521d8f2a4"
        # bind consentiti: percorso nel container -> (sorgente sull'host, modo). Una sorgente vuota non e' ammessa.
        self.binds: dict[str, tuple[str, str]] = {}
        for target, key, mode in (
            ("/repo", "RESTIC_REPO_DIR", "rw"),
            ("/run/restic-pass", "RESTIC_PASSWORD_FILE", "ro"),
            ("/source", "HOST_DATA_DIR", "ro"),
            ("/photos", "HOST_PHOTOS_DIR", "ro"),
        ):
            src = env.get(key, "").strip()
            if src.startswith("/"):
                self.binds[target] = (src, mode)
        self.binds["/cache"] = (env.get("RESTIC_CACHE_VOLUME", "hs_restic_cache"), "rw")
        # exec consentiti: container -> elenco di comandi esatti
        self.exec_rules: dict[str, list[list[str]]] = {
            "vaultwarden": [["/vaultwarden", "backup"]],
            "tailscale": [["tailscale", "status", "--json"]],
        }


def request_path(target):
    parts = urlsplit(target)
    raw = parts.path
    if (parts.scheme or parts.netloc or parts.fragment or not re.fullmatch(r"/[A-Za-z0-9._/-]*", raw)
            or "//" in raw or any(x in (".", "..") for x in raw.split("/"))):
        raise Deny("percorso non canonico")
    query = parse_qs(parts.query, keep_blank_values=True)
    if any(len(values) != 1 for values in query.values()):
        raise Deny("parametri duplicati")
    return VERSION_PREFIX.sub("", raw), query


def inspect_public(info):
    """Solo i campi usati dal pannello: niente Env, bind, comandi o credenziali."""
    conf = info.get("Config") or {}
    # Docker SDK containers.run(detach=False) usa solo il tipo di log driver per leggere stdout.
    # Non esporre LogConfig.Config (puo\' contenere credenziali) ne\' gli altri dati di HostConfig.
    log_type = ((info.get("HostConfig") or {}).get("LogConfig") or {}).get("Type")
    return {**{k: info[k] for k in ("Id", "Name", "State", "RestartCount", "Image", "Created") if k in info},
            "Config": {"Image": conf.get("Image"), "Labels": conf.get("Labels") or {}, "Tty": bool(conf.get("Tty"))},
            "HostConfig": {"LogConfig": {"Type": log_type}}}


class Gate:
    def __init__(self, cfg: Config, upstream_json=None):
        self.cfg = cfg
        self._upstream_json = upstream_json or self._http_json

    # ------------------------------------------------------------ colloquio con Docker (solo letture)
    def _http_json(self, path: str):
        conn = _UnixHTTPConnection(self.cfg.upstream)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            data = resp.read(1024 * 1024)
            if resp.status == 404:
                return None
            if resp.status != 200:
                raise Deny(f"Docker ha risposto {resp.status} a una verifica interna")
            return json.loads(data)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise Deny(f"verifica interna non riuscita: {exc}")
        finally:
            conn.close()

    # ------------------------------------------------------------ identificazione dei container
    def identify(self, ref: str) -> tuple[str, str]:
        """(tipo, nome): tipo 'panel' = container del pannello, 'job' = job di backup, 'missing' = non esiste (Docker rispondera' 404)."""
        if ref in self.cfg.panel:
            return "panel", ref
        if ref == JOB_NAME:
            return "job", ref
        if HEX_ID.fullmatch(ref):
            info = self._upstream_json(f"/containers/{ref}/json")
            if info is None:
                return "missing", ref
            name = str(info.get("Name", "")).lstrip("/")
            if name in self.cfg.panel:
                return "panel", name
            conf = info.get("Config") or {}
            if (conf.get("Labels") or {}).get(GATE_LABEL) == "1" and conf.get("Image") == self.cfg.image:
                return "job", name
        raise Deny(f"container non ammesso: {ref}")

    # ------------------------------------------------------------ regole
    def decide(self, method: str, target: str, body: bytes) -> bytes | None:
        """Lascia passare (None) o ritorna il corpo riscritto; rifiuta con Deny."""
        path, query = request_path(target)
        if method in ("GET", "HEAD") and body:
            raise Deny("lettura con corpo non ammessa")
        seg = [s for s in path.split("/") if s]

        if method in ("GET", "HEAD") and path in ("/_ping", "/version"):
            return
        if method == "GET" and path == "/containers/json":
            return
        if len(seg) == 3 and seg[0] == "containers":
            return self._container_action(method, seg[1], seg[2], body, query)
        if len(seg) == 2 and seg[0] == "containers" and method == "DELETE":
            kind, _ = self.identify(seg[1])
            if kind in ("job", "missing"):
                return
            raise Deny("si puo' rimuovere solo il job di backup")
        if method == "POST" and path == "/containers/create":
            return self._create(query, body)   # unico caso in cui il corpo cambia: si aggiunge l'etichetta del filtro
        if method == "POST" and path == "/images/create":
            return self._pull(query)
        if len(seg) == 3 and seg[0] == "exec" and ((method == "GET" and seg[2] == "json") or (method == "POST" and seg[2] == "start")):
            if seg[2] == "start":
                self._json_keys(body, EXEC_START_KNOWN, "exec start")
            return self._exec_allowed(seg[1])
        raise Deny(f"{method} {path} non e' permesso")

    def _container_action(self, method: str, ref: str, action: str, body: bytes, query: dict) -> None:
        kind, name = self.identify(ref)
        if method == "GET" and action == "json":
            return
        if method == "GET" and action == "stats" and kind == "panel":
            return
        if method == "GET" and action == "logs":
            if kind == "job":
                return
            if kind == "panel":
                tail = query.get("tail", [""])
                if (len(tail) == 1 and re.fullmatch(r"[0-9]{1,3}", tail[0]) and 1 <= int(tail[0]) <= 200
                        and query.get("follow", ["0"]) in (["0"], ["false"], ["False"])
                        and set(query) <= {"tail", "follow", "stdout", "stderr", "timestamps"}):
                    return
                raise Deny("log: sono ammesse solo letture limitate senza follow")
        if method == "POST" and action == "start" and kind in ("panel", "job"):
            return
        if method == "POST" and action in ("stop", "restart") and kind == "panel" and name not in {"tailscale", "pihole", "unbound"}:
            return
        if method == "POST" and action == "wait" and kind == "job":
            return
        if method == "POST" and action == "exec":
            return self._exec_create(name, body)
        raise Deny(f"{method} /containers/<{kind}>/{action} non e' permesso")

    def _json_keys(self, body: bytes, known: set[str], what: str) -> dict:
        try:
            data = json.loads(body or b"{}")
        except ValueError:
            raise Deny(f"{what}: corpo non valido")
        if not isinstance(data, dict):
            raise Deny(f"{what}: corpo non valido")
        extra = set(data) - known
        if extra:
            raise Deny(f"{what}: campi non ammessi: {sorted(extra)}")
        return data

    def _exec_create(self, name: str, body: bytes) -> None:
        rules = self.cfg.exec_rules.get(name)
        if not rules:
            raise Deny(f"exec non permesso nel container {name}")
        data = self._json_keys(body, EXEC_KNOWN, "exec")
        if data.get("Privileged") or data.get("User") or data.get("Env") or data.get("Tty") or data.get("AttachStdin"):
            raise Deny("exec: privilegi, utente, variabili, tty e stdin non sono ammessi")
        if data.get("Cmd") not in rules:
            raise Deny(f"exec: comando non ammesso in {name}")

    def _exec_allowed(self, exec_id: str) -> None:
        if not HEX_ID.fullmatch(exec_id):
            raise Deny("identificativo exec non valido")
        info = self._upstream_json(f"/exec/{exec_id}/json")
        if info is None:
            return   # non esiste: Docker rispondera' 404
        pc = info.get("ProcessConfig") or {}
        cmd = [pc.get("entrypoint", "")] + list(pc.get("arguments") or [])
        kind, name = self.identify(str(info.get("ContainerID", "")))
        if kind != "panel" or cmd not in self.cfg.exec_rules.get(name, []) or pc.get("privileged") or pc.get("user") or pc.get("tty"):
            raise Deny("exec: non e' uno di quelli ammessi")

    def _pull(self, query: dict) -> None:
        def split(img: str) -> tuple[str, str]:
            if "@" in img:
                repo, _, digest = img.partition("@")
                return repo, digest
            if ":" in img.rsplit("/", 1)[-1]:
                repo, _, tag = img.rpartition(":")
                return repo, tag
            return img, "latest"

        from_image = (query.get("fromImage") or [""])[0]
        tag = (query.get("tag") or [""])[0]
        want = split(self.cfg.image)
        got = split(from_image) if not tag else (from_image, tag)
        if got != want or any(k not in ("fromImage", "tag") for k in query):
            raise Deny("si puo' scaricare solo l'immagine di Restic")

    def _create(self, query: dict, body: bytes) -> bytes:
        name = (query.get("name") or [None])[0]
        if name not in (None, "", JOB_NAME) or any(k != "name" for k in query):
            raise Deny("si puo' creare solo il job di backup")
        data = self._json_keys(body, CREATE_KNOWN, "create")
        if data.get("Image") != self.cfg.image:
            raise Deny("create: immagine non ammessa")
        for k in CREATE_MUST_BE_EMPTY:
            if not _empty(data.get(k)):
                raise Deny(f"create: il campo {k} deve essere vuoto")
        cmd = data.get("Cmd")
        if not valid_restic_command(cmd):
            raise Deny("create: comando Restic non ammesso")
        env = data.get("Env") or []
        if not isinstance(env, list):
            raise Deny("create: variabili non valide")
        seen = set()
        fixed = {"RESTIC_PASSWORD_FILE": "/run/restic-pass", "RESTIC_CACHE_DIR": "/cache", "GOMAXPROCS": "2"}
        for e in env:
            if not isinstance(e, str):
                raise Deny("create: variabile non valida")
            k, sep, v = e.partition("=")
            if not sep or k in seen or k not in CREATE_ENV_KEYS:
                raise Deny("create: variabile d'ambiente non ammessa")
            if k in fixed and v != fixed[k]:
                raise Deny("create: valore della variabile non ammesso")
            if k == "TZ" and not re.fullmatch(r"[A-Za-z0-9_+./-]{1,100}", v):
                raise Deny("create: TZ non valido")
            seen.add(k)
        if not set(fixed) <= seen:
            raise Deny("create: mancano variabili obbligatorie")
        labels = data.get("Labels") or {}
        if not isinstance(labels, dict) or set(labels) - CREATE_LABEL_KEYS:
            raise Deny("create: etichetta non ammessa")
        for t in (data.get("Volumes") or {}):
            if t not in self.cfg.binds:
                raise Deny(f"create: volume non ammesso: {t}")
        hc = data.get("HostConfig") or {}
        if not isinstance(hc, dict) or set(hc) - HOSTCONFIG_KNOWN:
            raise Deny(f"create: HostConfig con campi non ammessi: {sorted(set(hc) - HOSTCONFIG_KNOWN) if isinstance(hc, dict) else hc}")
        if hc.get("NetworkMode") != "none":
            raise Deny("create: solo network_mode none ammesso")
        if not isinstance(hc.get("CpuShares", 0), int) or isinstance(hc.get("CpuShares"), bool):
            raise Deny("create: CpuShares non valido")
        mounts = []
        for b in hc.pop("Binds", None) or []:
            if not isinstance(b, str):
                raise Deny("create: bind non valido")
            bits = b.split(":")
            if len(bits) != 3:
                raise Deny(f"create: bind non ammesso: {b}")
            src, target, mode = bits
            if target not in self.cfg.binds or self.cfg.binds[target] != (src, mode):
                raise Deny(f"create: montaggio non ammesso: {b}")
            # Docker crea directory mancanti con Binds. Mounts fallisce per
            # i bind assenti, anche se il disco sparisce dopo il controllo.
            mounts.append({
                "Type": "bind" if src.startswith("/") else "volume",
                "Source": src, "Target": target, "ReadOnly": mode == "ro",
            })
        targets = {m["Target"] for m in mounts}
        required = {"/repo", "/run/restic-pass", "/cache"}
        if cmd[2] == "backup":
            if any(p.startswith("/source/") for p in cmd[len(BACKUP_PREFIX):] if p in {"/source/" + x for x in BACKUP_SOURCES}):
                required.add("/source")
            if "/photos" in cmd:
                required.add("/photos")
        if targets != required or len(mounts) != len(targets):
            raise Deny("create: montaggi mancanti, duplicati o non necessari")
        hc["Mounts"] = mounts
        hc["SecurityOpt"] = ["no-new-privileges:true"]
        hc["PidsLimit"] = 256
        data["HostConfig"] = hc
        data["Labels"] = {**labels, GATE_LABEL: "1"}
        return json.dumps(data).encode()


class MonitorGate(Gate):
    """API minima di sola lettura per Beszel, esposta soltanto via socket Unix."""
    def decide(self, method, target, body):
        path, query = request_path(target)
        if body or method not in ("GET", "HEAD"):
            raise Deny("monitor: sola lettura")
        if path in ("/_ping", "/version") and not query:
            return
        if method == "GET" and path in ("/containers/json", "/info") and not query:
            return
        if method == "GET" and re.fullmatch(r"/containers/[0-9a-f]{12,64}/json", path) and not query:
            return
        if method == "GET" and re.fullmatch(r"/containers/[0-9a-f]{12,64}/stats", path):
            if query.get("stream") in (["0"], ["false"]) and set(query) <= {"stream", "one-shot"}:
                return
        raise Deny("monitor: endpoint non ammesso")


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float = 10):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


# ---------------------------------------------------------------- server
def _read_request(rfile):
    """Legge riga, intestazioni e corpo (solo con Content-Length). Ritorna (metodo, target, versione, intestazioni, corpo)."""
    line = rfile.readline(8192)
    if not line:
        return None
    try:
        method, target, version = line.decode("latin-1").rstrip("\r\n").split(" ", 2)
    except ValueError:
        raise Deny("richiesta malformata")
    headers: list[tuple[str, str]] = []
    total = 0
    while True:
        h = rfile.readline(8192)
        total += len(h)
        if total > 32 * 1024 or len(headers) > 64:
            raise Deny("intestazioni troppo grandi")
        if h in (b"\r\n", b"\n", b""):
            break
        name, _, value = h.decode("latin-1").partition(":")
        headers.append((name.strip(), value.strip()))
    lower = {}
    for k, v in headers:
        key = k.lower()
        if not re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+", k) or key in lower or any(ord(c) < 32 or ord(c) == 127 for c in v):
            raise Deny("intestazioni non valide o duplicate")
        lower[key] = v
    if "transfer-encoding" in lower:
        raise Deny("Transfer-Encoding non supportato")
    if version not in ("HTTP/1.0", "HTTP/1.1") or not target.startswith("/") or target.startswith("//") or any(ord(c) <= 32 or ord(c) >= 127 for c in target):
        raise Deny("request target non valido")
    try:
        length = int(lower.get("content-length", "0") or 0)
    except ValueError:
        raise Deny("Content-Length non valido")
    if length < 0 or length > MAX_BODY:
        raise Deny("corpo troppo grande")
    body = rfile.read(length) if length else b""
    if len(body) != length:
        raise Deny("corpo incompleto")
    return method.upper(), target, version, headers, body


def _respond(sock: socket.socket, status: int, message: str) -> None:
    payload = json.dumps({"message": f"docker-gate: {message}"}).encode()
    reason = {400: "Bad Request", 403: "Forbidden", 404: "Not Found", 502: "Bad Gateway"}.get(status, "Error")
    head = f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
    try:
        sock.sendall(head.encode() + payload)
    except OSError:
        pass


def _json_response(sock, value):
    body = json.dumps(value).encode("utf-8")
    sock.sendall(f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)


def _relay(client: socket.socket, upstream: socket.socket, idle: float = 900.0) -> None:
    """Solo risposte da Docker. Mai inoltrare altri byte del client dopo la richiesta autorizzata."""
    while select.select([upstream], [], [], idle)[0]:
        data = upstream.recv(65536)
        if not data:
            return
        client.sendall(data)


def make_handler(gate: Gate):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            sock = self.request
            sock.settimeout(30)
            try:
                req = _read_request(self.rfile)
                if req is None:
                    return
                method, target, version, headers, body = req
                new_body = gate.decide(method, target, body)
                path, _ = request_path(target)
                if method == "GET" and re.fullmatch(r"/containers/[^/]+/json", path):
                    info = gate._http_json(path)
                    if info is None:
                        _respond(sock, 404, "container non trovato")
                    else:
                        _json_response(sock, inspect_public(info))
                    return
                if isinstance(gate, MonitorGate) and path == "/info":
                    info = gate._http_json(path) or {}
                    allowed = ("ID", "Name", "ServerVersion", "NCPU", "MemTotal", "OperatingSystem", "Architecture", "OSType", "Containers", "ContainersRunning", "ContainersPaused", "ContainersStopped", "Images", "Driver")
                    _json_response(sock, {k: info[k] for k in allowed if k in info})
                    return
                if new_body is not None:
                    body = new_body
                    headers = [(k, v) for k, v in headers if k.lower() != "content-length"] + [("Content-Length", str(len(body)))]
            except Deny as exc:
                print(f"NEGATO {exc}", flush=True)
                _respond(sock, 403, str(exc))
                return
            except (OSError, ValueError):
                return
            # Ricostruzione delle intestazioni: niente hop-by-hop o framing controllato dal client.
            # L'upgrade dell'SDK serve solo per leggere l'output degli exec fissi, mai per stdin.
            upgrade = method == "POST" and bool(re.fullmatch(r"(?:/v\d+(?:\.\d+)?)?/exec/[0-9a-f]{12,64}/start", urlsplit(target).path)) and any(k.lower() == "upgrade" for k, _ in headers)
            out = [f"{method} {target} HTTP/1.1", "Host: localhost", f"Content-Length: {len(body)}"]
            if body:
                out.append("Content-Type: application/json")
            if upgrade:
                out += ["Connection: Upgrade", "Upgrade: tcp"]
            else:
                out.append("Connection: close")
            raw = ("\r\n".join(out) + "\r\n\r\n").encode("latin-1") + body
            up = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                up.settimeout(10)
                up.connect(gate.cfg.upstream)
                up.settimeout(None)
                up.sendall(raw)
                sock.settimeout(None)
                _relay(sock, up)
            except OSError as exc:
                _respond(sock, 502, f"Docker non raggiungibile: {exc}")
            finally:
                up.close()

    return Handler


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32


def main() -> None:
    cfg = Config()
    monitor_socket = os.environ.get("MONITOR_SOCKET")
    if monitor_socket:
        class UnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
            daemon_threads = True
        if os.path.lexists(monitor_socket):
            if not stat.S_ISSOCK(os.lstat(monitor_socket).st_mode):
                raise SystemExit("MONITOR_SOCKET non è un socket")
            os.unlink(monitor_socket)
        old_umask = os.umask(0o177)
        try:
            srv = UnixServer(monitor_socket, make_handler(MonitorGate(cfg)))
        finally:
            os.umask(old_umask)
        try:
            srv.serve_forever()
        finally:
            srv.server_close()
        return
    if not cfg.panel:
        raise SystemExit("GATE_CONTAINERS e' vuoto: nessun container ammesso")
    srv = _Server(("0.0.0.0", cfg.port), make_handler(Gate(cfg)))
    print(f"docker-gate in ascolto sulla porta {cfg.port}: {len(cfg.panel)} container, immagine {cfg.image}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
