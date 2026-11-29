import os
import shutil
import subprocess
import tarfile
from pathlib import Path


def test_backup_vaultwarden_rispetta_i_percorsi_configurati(tmp_path):
    root = tmp_path / "checkout"
    scripts = root / "src" / "scripts"
    scripts.mkdir(parents=True)
    script = Path(__file__).resolve().parents[2] / "scripts" / "backup-vaultwarden.sh"
    shutil.copy(script, scripts)

    # Lascia una copia vecchia nel percorso di default per scoprire un eventuale fallback.
    old = root / "data" / "vaultwarden"
    old.mkdir(parents=True)
    (old / "db.sqlite3").write_text("vecchio")
    data = tmp_path / "dati ssd"
    vault = data / "vaultwarden"
    vault.mkdir(parents=True)
    (vault / "db.sqlite3").write_text("corrente")
    (vault / "attachments").mkdir()
    (vault / "attachments" / "prova").write_text("allegato")
    output = tmp_path / "copie vault"
    (root / ".env").write_text(
        f"DATA_DIR='{data}'\nBACKUP_DIR='{output}'\n"
        "BACKUP_PASSPHRASE_FILE=\nALLOW_PLAINTEXT_BACKUP=1\n"
    )
    docker = tmp_path / "docker"
    docker.write_text("#!/bin/sh\n[ \"$1\" = exec ]\n")
    docker.chmod(0o700)

    subprocess.run(
        ["bash", scripts / script.name],
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        check=True,
    )
    archive, = output.glob("vaultwarden-*.tar.gz")
    with tarfile.open(archive) as files:
        assert files.extractfile("./db.sqlite3").read() == b"corrente"
        assert files.extractfile("./attachments/prova").read() == b"allegato"
