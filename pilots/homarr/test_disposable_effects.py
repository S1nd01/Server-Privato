"""Opt-in real Docker and Restic smoke test. Never targets an existing stack.

Run with backend dependencies installed and specify the IDs of local images:
  RUN_DISPOSABLE_EFFECTS=1 EFFECTS_SERVICE_IMAGE=sha256:... \
    EFFECTS_RESTIC_IMAGE=sha256:... \
    PYTHONPATH=src/backend python pilots/homarr/test_disposable_effects.py
The service image needs /bin/sh and sleep. No images are pulled.
"""
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest.mock import patch

import docker
from docker.errors import NotFound

from app import backup, main

if __name__ != "__main__" or os.environ.get("RUN_DISPOSABLE_EFFECTS") != "1":
    raise SystemExit("Run explicitly with RUN_DISPOSABLE_EFFECTS=1 and two local image IDs")

service_image = os.environ.get("EFFECTS_SERVICE_IMAGE", "")
restic_image = os.environ.get("EFFECTS_RESTIC_IMAGE", "")
assert all(re.fullmatch("sha256:[0-9a-f]{64}", x) for x in (service_image, restic_image))
client = docker.DockerClient(base_url="unix:///var/run/docker.sock", timeout=15)
assert all(client.images.get(x).id == x for x in (service_image, restic_image))
prefix = "homarr-smoke-" + secrets.token_hex(8)
service, job = (prefix + "-" + s for s in ("service", "backup"))
run_uid = f"{os.getuid()}:{os.getgid()}"
label = "homarr.disposable.test"
job_label = prefix + ".restic"
ownership = {label: prefix}


def scoped_get(name):
    if name not in {service, job}:
        raise NotFound("Not a disposable test resource")
    result = client.containers.get(name)
    assert result.labels.get(label) == prefix
    return result


with TemporaryDirectory(prefix="homarr-effects-") as directory:
    root = Path(directory).resolve()
    data, parent, panel = (root / part for part in ("source", "archives", "panel"))
    repo, key = parent / "restic", root / "password"
    cache = str(root / "cache")
    fixture = data / "jellyfin/config/example.txt"
    for folder in (repo, fixture.parent, panel, Path(cache)):
        folder.mkdir(parents=True, mode=0o700)
    key.touch(mode=0o600)
    key.write_text(secrets.token_urlsafe(32) + "\n")

    env = dict(RESTIC_IMAGE=restic_image, RESTIC_REPO_DIR=str(repo),
               RESTIC_PASSWORD_FILE=str(key), HOST_DATA_DIR=str(data),
               BACKUP_MOUNT_PARENT=str(parent), BACKUP_DISK_DIR="", HOST_PHOTOS_DIR="",
               RESTIC_KEEP_LAST="1")
    valid_binds = {str(repo): {"bind": "/repo", "mode": "rw"},
                   str(key): {"bind": "/run/restic-pass", "mode": "ro"},
                   str(data): {"bind": "/source", "mode": "ro"},
                   cache: {"bind": "/cache", "mode": "rw"}}

    def safe_run(image, cmd, **kw):
        assert image == restic_image and kw.get("name") == job and cmd[:2] == ["-r", "/repo"]
        assert cmd[2] in {"init", "backup"}
        if cmd[2] == "backup":
            assert kw.get("volumes") == valid_binds
        else:
            assert kw.get("volumes") == {k: v for k, v in valid_binds.items() if k != str(data)}
        return client.containers.run(image, cmd, **(kw | {
            "labels": kw["labels"] | ownership, "network_disabled": True,
            "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"], "user": run_uid,
        }))

    def test_list(**kwargs):
        filters = dict(kwargs.get("filters", {}))
        assert filters == {"label": job_label, "status": "running"}
        try:
            candidate = scoped_get(job)
        except NotFound:
            return []
        return [candidate] if candidate.status == "running" and candidate.labels.get(job_label) == "1" else []

    wrapper = SimpleNamespace(
        containers=SimpleNamespace(get=scoped_get, list=test_list, run=safe_run),
        api=SimpleNamespace(containers=lambda **kw: client.api.containers(
            all=kw.get("all", False), filters={"label": f"{label}={prefix}"})),
    )

    def read_archive(*args):
        return client.containers.run(restic_image, ["-r", "/repo", "--no-lock", "--no-cache", *args],
            remove=True, network_disabled=True, labels=ownership, cap_drop=["ALL"], user=run_uid,
            security_opt=["no-new-privileges:true"],
            environment={"RESTIC_PASSWORD_FILE": "/run/restic-pass", "GOMAXPROCS": "2"},
            volumes={str(repo): {"bind": "/repo", "mode": "ro"}, str(key): valid_binds[str(key)]})

    def run_job(kind, **kwargs):
        backup.start_job(wrapper, kind, **kwargs)
        container = scoped_get(job)
        assert container.wait(timeout=45, condition="not-running")["StatusCode"] == 0, container.logs(tail=6).decode(errors="replace")
        for _ in range(25):
            container.reload()
            if container.status == "exited":
                break
            time.sleep(.2)
        assert container.status == "exited", container.status

    try:
        client.containers.create(service_image, ["-c", "trap 'exit 0' TERM; while :; do sleep 1; done"], entrypoint="/bin/sh",
            name=service, network_disabled=True, labels=ownership, cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"])
        with patch.object(main, "_client", lambda: wrapper), patch.dict(
                main.SERVICES, {"homarr-smoke": dict(main.SERVICES["jellyfin"], containers=[service])}), \
                patch.object(main.desired, "FILE", panel / "stopped.txt"):
            assert main.start("homarr-smoke")["status"] == "running"
            assert main.stop("homarr-smoke")["status"] == "stopped"
            assert main.desired.read() == [service]
            assert main.start("homarr-smoke")["status"] == "running"
            assert main.restart("homarr-smoke")["status"] == "running"
            assert main.desired.read() == []
        print("PASS: real start, stop and restart of a disposable Docker service")

        with patch.dict(os.environ, env), patch.multiple(
                backup, JOB_NAME=job, LABEL=job_label, CACHE_VOLUME=cache, LOCAL_DATA=data,
                LOCAL_PARENT=parent, LOCAL_PASS=key, LOCAL_PHOTOS=root / "no-photos",
                STATE_FILE=panel / "backup.json",
                # This fixture has no Vaultwarden database and must not access the real service.
                _vaultwarden_dump=lambda _client: []):
            run_job("init")
            snapshots = []
            for payload in ("first version\n", "second version\n"):
                fixture.write_text(payload)
                run_job("backup", preserve_existing=True)
                snapshots.append({s["id"] for s in json.loads(read_archive("snapshots", "--json"))})
                assert "retention_pending" not in backup._load_state()
            assert len(snapshots[0]) == 1 and len(snapshots[1]) == 2 and snapshots[0] < snapshots[1]
            assert read_archive("dump", next(iter(snapshots[0])),
                "/source/jellyfin/config/example.txt") == b"first version\n"
            assert read_archive("dump", next(iter(snapshots[1] - snapshots[0])),
                "/source/jellyfin/config/example.txt") == b"second version\n"
        print("PASS: real Restic backup keeps and restores both snapshots with keep-last=1")
    finally:
        for name in (job, service):
            try:
                scoped_get(name).remove(force=True)
            except NotFound:
                pass
