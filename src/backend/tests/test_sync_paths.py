import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def project(tmp_path):
    checkout = tmp_path / "project"
    scripts = checkout / "src" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(ROOT / ".env.example", checkout)
    for name in ("start.sh", "sync-env.sh"):
        shutil.copy(ROOT / "src/scripts" / name, scripts)
    (scripts / "post-avvio.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
    (scripts / "post-avvio.sh").chmod(0o755)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text("""#!/usr/bin/env bash
printf '%s\\n' "$*" >> docker.calls
if [ "$*" = "compose config --format json" ]; then
  value="$(sed -n 's/^CORE_EXCLUSIVE_ENABLED=//p' .env | head -n1)"
  printf '{"services":{"backend":{"environment":{"CORE_EXCLUSIVE_ENABLED":"%s"}}}}\\n' "${value:-0}"
fi
""")
    docker.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "HS_VW_CRON": "0"}
    settings = {
        "RESTIC_PASSWORD_FILE": str(tmp_path / "restic-pass"),
        "BACKUP_PASSPHRASE_FILE": str(tmp_path / "vaultwarden-pass"),
    }
    return checkout, env, settings


def run(project, script, *args):
    checkout, env, settings = project
    (checkout / ".env").write_text("".join(f"{key}={value}\n" for key, value in settings.items()))
    return subprocess.run(
        ["bash", checkout / "src/scripts" / script, *args],
        env=env, stdin=subprocess.DEVNULL, text=True, capture_output=True,
    )


@pytest.mark.parametrize("script,args", [("start.sh", ["frontend"]), ("sync-env.sh", ["--percorsi"])])
def test_percorsi_personalizzati_restano_configurati(project, tmp_path, script, args):
    checkout, _, settings = project
    paths = {
        "DATA_DIR": tmp_path / "ssd-dati",
        "BACKUP_DIR": tmp_path / "ssd-backup" / "vaultwarden",
        "RESTIC_REPO_DIR": tmp_path / "ssd-backup" / "restic",
        "BACKUP_MOUNT_PARENT": tmp_path / "ssd-backup",
    }
    for path in paths.values():
        path.mkdir(parents=True, exist_ok=True)
    settings.update(paths)
    result = run(project, script, *args)
    assert result.returncode == 0, result.stderr
    values = (checkout / ".env").read_text().splitlines()
    assert all(f"{key}={path}" in values for key, path in paths.items())
    assert (paths["DATA_DIR"] / "immich/postgres").is_dir()
    assert not (checkout / "data").exists()
    if script == "start.sh":
        assert "compose up -d --build --remove-orphans frontend" in (checkout / "docker.calls").read_text()


def test_avvio_si_ferma_se_data_dir_personalizzata_manca(project, tmp_path):
    checkout, _, settings = project
    settings["DATA_DIR"] = tmp_path / "disco-scollegato"
    result = run(project, "start.sh", "frontend")
    assert result.returncode != 0
    assert "DATA_DIR non disponibile" in result.stderr
    assert not settings["DATA_DIR"].exists()
    assert not (checkout / "docker.calls").exists()


def test_percorsi_predefiniti(project):
    checkout, _, _ = project
    result = run(project, "sync-env.sh")
    assert result.returncode == 0, result.stderr
    values = (checkout / ".env").read_text().splitlines()
    assert f"BACKUP_DIR={checkout}/data/backups/vaultwarden" in values
    assert f"RESTIC_REPO_DIR={checkout}/data/backups/restic" in values


def test_archivio_su_disco_rimovibile_assente_non_viene_creato(project, tmp_path):
    checkout, _, settings = project
    disk = tmp_path / "rimovibile"
    repo = disk / "homeserver-restic"
    settings.update(BACKUP_DISK_DIR=disk, RESTIC_REPO_DIR=repo, BACKUP_MOUNT_PARENT=tmp_path)
    result = run(project, "sync-env.sh", "--percorsi")
    assert result.returncode == 0, result.stderr
    assert f"RESTIC_REPO_DIR={repo}" in (checkout / ".env").read_text().splitlines()
    assert not disk.exists()


def test_exclusive_blocks_legacy_start(project):
    checkout, _, settings = project
    settings["CORE_EXCLUSIVE_ENABLED"] = "1"
    result = run(project, "start.sh", "frontend")
    assert result.returncode != 0
    assert "Core esclusivo" in result.stderr
    assert "compose up" not in (checkout / "docker.calls").read_text()
