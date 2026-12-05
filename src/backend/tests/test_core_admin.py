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


def vpn_config():
    return cfg(backend={"environment": {"CORE_EXCLUSIVE_ENABLED": "1", "CORE_REQUIRE_DOWNLOAD_VPN": "1"}},
               gluetun={"restart": "no", "environment": {"FIREWALL": "on", "VPN_TYPE": "wireguard",
                                                        "FIREWALL_OUTBOUND_SUBNETS": "10.89.14.0/27"}},
               qbittorrent={"restart": "no", "network_mode": "service:gluetun"})


def test_prepare_vpn_dry_run_and_reject_active(monkeypatch, capsys):
    monkeypatch.setattr(admin, "inspect_known", lambda *args: {})
    monkeypatch.setattr(admin, "run", lambda *a, **k: pytest.fail("mutation"))
    admin.prepare_vpn(vpn_config(), False)
    assert "create --force-recreate gluetun qbittorrent" in capsys.readouterr().out
    monkeypatch.setattr(admin, "inspect_known", lambda *args: {"jellyfin": {"status": "running"}})
    with pytest.raises(RuntimeError, match="Prima arrestare"):
        admin.prepare_vpn(vpn_config(), True)


def test_prepare_vpn_rejects_direct_and_policy_off():
    model = vpn_config()
    model["services"]["qbittorrent"]["network_mode"] = "bridge"
    with pytest.raises(RuntimeError, match="non conforme"):
        admin.vpn_services(model)
    model = vpn_config()
    model["services"]["backend"]["environment"]["CORE_REQUIRE_DOWNLOAD_VPN"] = "0"
    with pytest.raises(RuntimeError, match="CORE_REQUIRE_DOWNLOAD_VPN"):
        admin.vpn_services(model)


def test_prepare_vpn_checks_new_id(monkeypatch):
    rows = {"gluetun": {"status": "created", "restart": "no", "id": "new-g"},
            "qbittorrent": {"status": "created", "restart": "no", "id": "new-q"}}
    monkeypatch.setattr(admin, "inspect_known", lambda *args: rows)
    commands = []
    def run(args, capture=False):
        commands.append(args)
        return "container:old-g"
    monkeypatch.setattr(admin, "run", run)
    with pytest.raises(RuntimeError, match="non condivide"):
        admin.prepare_vpn(vpn_config(), True)
    assert commands[0][-3:] == ["--force-recreate", "gluetun", "qbittorrent"]
    assert all("up" not in cmd for cmd in commands)


def jd_config(path, uid, gid):
    return cfg(backend={"environment": {"HOST_DATA_DIR": str(path)}},
               jdownloader={"environment": {"USER_ID": str(uid), "GROUP_ID": str(gid)},
                            "volumes": [
                                {"target": "/config", "source": str(path / "jdownloader/config")},
                                {"target": "/output", "source": str(path / "media/downloads/jdownloader")}]})

def test_jd_paths_do_not_replace_auth(tmp_path, monkeypatch):
    import os
    uid, gid = os.getuid(), os.getgid()
    if uid == 0 or gid == 0:
        pytest.skip("prepare is deliberately non-root")
    conf = tmp_path / "jdownloader/config"
    conf.mkdir(parents=True)
    auth = conf / "webauth-htpasswd"
    content = "test:" + "$" + "2y" + "$" + "05" + "$" + "." * 53 + "\n"
    auth.write_text(content)
    auth.chmod(0o600)
    monkeypatch.setattr(admin.subprocess, "run", lambda *a, **k: pytest.fail("password changed"))
    admin.prepare_jdownloader_paths(jd_config(tmp_path, uid, gid))
    assert auth.read_text() == content
    assert (tmp_path / "media/downloads/jdownloader").is_dir()
    assert conf.stat().st_mode & 0o777 == 0o700
    auth.chmod(0o644)
    with pytest.raises(RuntimeError, match="Permessi"):
        admin.prepare_jdownloader_paths(jd_config(tmp_path, uid, gid))


def test_jd_symlink_refused(tmp_path):
    import os
    uid, gid = os.getuid(), os.getgid()
    if uid == 0 or gid == 0:
        pytest.skip("prepare is deliberately non-root")
    other = tmp_path / "other"
    other.mkdir()
    (tmp_path / "jdownloader").symlink_to(other, target_is_directory=True)
    with pytest.raises(RuntimeError, match="Link simbolico"):
        admin.prepare_jdownloader_paths(jd_config(tmp_path, uid, gid))
