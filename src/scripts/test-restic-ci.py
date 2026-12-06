#!/usr/bin/env python3
"""CI only. Real Restic image and Gate, no real user data or external repository."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

if os.environ.get("GITHUB_ACTIONS") != "true":
    raise SystemExit("Test riservato alla CI.")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/backend"))
import docker
from app import backup


def main():
    raw = docker.from_env()
    # Do not touch a pre-existing job, even on a runner.
    try:
        raw.containers.get("restic_job")
    except docker.errors.NotFound:
        pass
    else:
        raise RuntimeError("restic_job già presente")
    image = backup._cfg()["image"]
    raw.images.pull(image)
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        data = root / "data"
        panel = data / "panel"
        repo = root / "repo"
        for path in (panel, repo, data / "music"):
            path.mkdir(parents=True, exist_ok=True)
        (data / "music" / "sample.flac").write_bytes(b"synthetic test data only")
        password = root / "pass"
        password.write_text("synthetic-restic-ci-only\n")
        password.chmod(0o600)
        # Separate Gate instance and actual SDK; no listening port published by Docker.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = {
            "RESTIC_IMAGE": image, "RESTIC_REPO_DIR": str(repo),
            "RESTIC_PASSWORD_FILE": str(password), "HOST_DATA_DIR": str(data),
            "HOST_PHOTOS_DIR": "", "BACKUP_DISK_DIR": "", "BACKUP_MOUNT_PARENT": str(root),
            "CORE_EXCLUSIVE_ENABLED": "0", "CORE_RESERVE_DISK_GIB": "0", "BACKUP_RESERVE_GIB": "0",
            "RESTIC_INCLUDE_MUSIC": "1", "RESTIC_INCLUDE_MEDIA": "0", "RESTIC_INCLUDE_FILES": "0",
            "GATE_CONTAINERS": "vaultwarden", "LISTEN_PORT": str(port),
        }
        os.environ.update(env)
        backup.LOCAL_DATA, backup.LOCAL_PARENT, backup.LOCAL_PASS = data, root, password
        backup.STATE_FILE = panel / "backup.json"
        # Unique cache for test: Gate and backend must agree.
        backup.CACHE_VOLUME = "hs_restic_test_" + root.name
        env["RESTIC_CACHE_VOLUME"] = backup.CACHE_VOLUME
        proc = subprocess.Popen([sys.executable, str(ROOT / "src/docker-gate/gate.py")],
                                env={**os.environ, **env}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        client = None
        try:
            for _ in range(50):
                if proc.poll() is not None:
                    raise RuntimeError(f"Gate terminato durante avvio: {proc.returncode}")
                try:
                    client = docker.DockerClient(base_url=f"tcp://127.0.0.1:{port}", timeout=60)
                    if client.ping():
                        break
                except docker.errors.DockerException:
                    time.sleep(.2)
            else:
                raise RuntimeError("Gate non disponibile")
            backup.get_client = lambda: client
            def run_job(kind):
                info = backup.start_job(client, kind)
                assert not info["legacy"], info
                job = client.containers.get(backup.JOB_NAME)
                assert job.attrs["HostConfig"]["NetworkMode"] == "none"
                code = job.wait(timeout=120)["StatusCode"]
                assert code == 0, (kind, code, job.logs(tail=10).decode(errors="replace"))
                if kind == "backup":
                    # No lifespan worker in this script: drive the same phases explicitly.
                    for _ in range(600):
                        if not backup._load_state().get("retention_pending"):
                            break
                        try:
                            backup._advance_retention(client)
                        except backup.Busy:
                            pass
                        time.sleep(.2)
                    assert not backup._load_state().get("retention_pending"), backup._load_state()
                    assert not backup._load_state().get("retention_error"), backup._load_state()
                # Observe exited state through list (Docker may lag briefly).
                for _ in range(50):
                    try:
                        backup.require_idle(client)
                        break
                    except backup.Busy:
                        time.sleep(.1)
                else:
                    raise RuntimeError("Job non terminato")
                result = backup.status()
                assert result["job"]["result"] == "ok" and not result["job"]["legacy"], result["job"]
                return result
            run_job("init")
            result = run_job("backup")
            assert result["last_complete_backup_at"]
            snaps = backup.snapshots()
            assert len(snaps) == 1 and "/source/music" in snaps[0]["paths"], snaps
            first_id = snaps[0]["id"]
            (data / "music" / "sample.flac").write_bytes(b"updated synthetic test data")
            run_job("backup")
            snaps = backup.snapshots()
            assert len(snaps) == 1 and snaps[0]["id"] != first_id, snaps
            run_job("check-data")
            print("API/Gate Restic: init, backup, snapshot, controllo integrale e isolamento rete OK.")
            # Restore test uses the same repository but not the privileged web API.
            restore = root / "restore"
            restore.mkdir()
            volumes = {str(repo): {"bind": "/repo", "mode": "rw"},
                       str(password): {"bind": "/run/restic-pass", "mode": "ro"},
                       str(restore): {"bind": "/restore", "mode": "rw"}}
            raw.containers.run(image, ["-r", "/repo", "restore", snaps[0]["id"], "--verify", "--target", "/restore"],
                               environment={"RESTIC_PASSWORD_FILE": "/run/restic-pass"}, volumes=volumes,
                               network_mode="none", remove=True)
            assert (restore / "source/music/sample.flac").read_bytes() == (data / "music/sample.flac").read_bytes()
            print("Ripristino dello snapshot creato via API: verificato.")
        finally:
            if client:
                client.close()
            try:
                raw.containers.get("restic_job").remove(force=True)
            except docker.errors.NotFound:
                pass
            proc.terminate()
            proc.wait(timeout=10)
            try:
                raw.volumes.get(backup.CACHE_VOLUME).remove()
            except docker.errors.NotFound:
                pass
            # Restic files written as root are not always deletable by the runner.
            raw.containers.run("python:3.12-slim",
                               ["python", "-c", "import shutil; shutil.rmtree('/test/repo', ignore_errors=True); shutil.rmtree('/test/restore', ignore_errors=True)"],
                               volumes={work: {"bind": "/test", "mode": "rw"}}, network_mode="none", remove=True)


if __name__ == "__main__":
    main()
