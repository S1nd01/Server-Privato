import importlib.util
from pathlib import Path
import pytest

SPEC = importlib.util.spec_from_file_location("unifica", Path(__file__).with_name("unifica-dati.py"))
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)


def write(root, name, content="x"):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)


@pytest.fixture
def roots(tmp_path):
    a, b = tmp_path / "homeserver-data", tmp_path / "data"
    a.mkdir()
    b.mkdir()
    return a, b


def test_disjoint_content_and_empty_scaffold(roots):
    a, b = roots
    write(a, "media/Film/a")
    write(b, "media/Film/b")
    write(a, "immich/postgres/PG_VERSION")
    (b / "immich/postgres").mkdir(parents=True)
    missing, conflicts = m.plan(a, b)
    assert not conflicts
    assert Path("media/Film/a") in missing
    assert Path("immich/postgres/PG_VERSION") in missing


def test_conflicting_file(roots):
    a, b = roots
    write(a, "photos/a", "a")
    write(b, "photos/a", "b")
    assert m.plan(a, b)[1]


def test_two_nonidentical_app_states(roots):
    a, b = roots
    write(a, "pihole/a")
    write(b, "pihole/b")
    assert m.plan(a, b)[1]


def test_identical_app_states(roots):
    a, b = roots
    write(a, "pihole/a")
    write(b, "pihole/a")
    assert m.plan(a, b) == ([], [])


def test_type_conflict_and_no_symlink_traversal(roots):
    a, b = roots
    (a / "photos").symlink_to("/nonexistent")
    (b / "photos").mkdir()
    assert m.plan(a, b)[1]


def test_fifo_rejected(roots):
    import os
    a, b = roots
    os.mkfifo(a / "fifo")
    with pytest.raises(m.MigrationError):
        m.plan(a, b)


def test_env_requires_canonical_path(roots, tmp_path):
    a, b = roots
    (tmp_path / ".env").write_text(f"DATA_DIR={a}\n")
    with pytest.raises(m.MigrationError):
        m.check_env(tmp_path, a, b)
    (tmp_path / ".env").write_text(f"DATA_DIR={b}\n")
    m.check_env(tmp_path, a, b)
    (tmp_path / ".env").write_text(f"DATA_DIR={b}\nBACKUP_DIR={a}/backups\n")
    with pytest.raises(m.MigrationError):
        m.check_env(tmp_path, a, b)

def test_rsync_never_overwrites_existing(roots):
    import shutil
    if not shutil.which("rsync"):
        pytest.skip("rsync non installato")
    a, b = roots
    write(a, "media/Film/nuovo", "new")
    write(a, "media/Film/uguale", "same")
    write(b, "media/Film/uguale", "same")
    write(b, "media/Film/attuale", "keep")
    write(a, "pihole/config/nuovo", "config")
    missing, conflicts = m.plan(a, b)
    assert not conflicts
    m.copy_missing(a, b, missing)
    assert m.plan(a, b) == ([], [])
    assert (b / "media/Film/attuale").read_text() == "keep"
    assert (a / "media/Film/nuovo").read_text() == "new"
