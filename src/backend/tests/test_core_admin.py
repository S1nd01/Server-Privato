import importlib.util
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[2] / "scripts/core-admin.py"
spec = importlib.util.spec_from_file_location("core_admin", PATH)
admin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(admin)


def cfg(**services):
    return {"name": "homeserver", "services": services}


def test_only_selected_module():
    model = cfg(copyparty={"container_name": "copyparty"}, jellyfin={})
    assert admin.module_services(model, "files") == ["copyparty"]


def test_foreign_dependency_refused():
    model = cfg(copyparty={"depends_on": {"jellyfin": {"condition": "service_started"}}}, jellyfin={})
    with pytest.raises(RuntimeError, match="dipendenza fuori"):
        admin.module_services(model, "files")


def test_optional_vpn_included_if_configured():
    names = admin.MODULES["download"].containers
    model = cfg(**{n: {} for n in names})
    model["services"]["qbittorrent"]["network_mode"] = "service:gluetun"
    assert admin.module_services(model, "download")[0] == "gluetun"
    del model["services"]["gluetun"]
    with pytest.raises(RuntimeError):
        admin.module_services(model, "download")
    del model["services"]["qbittorrent"]["network_mode"]
    assert admin.module_services(model, "download")[0] == "qbittorrent"


def test_reject_active_container():
    with pytest.raises(RuntimeError):
        admin.require_inactive({"copyparty": {"status": "running"}})


def test_dry_run_no_mutation(monkeypatch, capsys):
    monkeypatch.setattr(admin, "config", lambda: cfg(copyparty={}))
    monkeypatch.setattr(admin, "inspect_known", lambda *args: {})
    monkeypatch.setattr(admin, "run", lambda *a, **k: pytest.fail("mutation"))
    monkeypatch.setattr("sys.argv", ["core-admin.py", "prepare", "files"])
    assert admin.main() == 0
    assert "create --no-recreate copyparty" in capsys.readouterr().out


def test_essential_only():
    model = cfg(**{n: {} for n in admin.ESSENTIAL}, copyparty={})
    assert admin.essential_services(model) == list(admin.ESSENTIAL)
