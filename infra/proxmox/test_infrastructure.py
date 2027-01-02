import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "infra/proxmox" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


p = load("provision")
g = load("guest-preflight")


def config():
    return json.loads((ROOT / "infra/proxmox/guests.example.json").read_text())


def test_plan_no_start_no_privileged():
    c = p.validate(config())
    vm = p.command(c, "homeserver")
    assert vm[:3] == ["qm", "create", "100"]
    assert vm[vm.index("--onboot") + 1] == "0"
    assert "order=ide2;scsi0" in vm
    for role in ("dns", "access"):
        cmd = p.command(c, role)
        assert cmd[:2] == ["pct", "create"]
        assert cmd[cmd.index("--unprivileged") + 1] == "1"
        assert cmd[cmd.index("--start") + 1] == "0"
        assert not any("nesting" in arg or "/dev/net/tun" in arg for arg in cmd)


@pytest.mark.parametrize("mutate", [
    lambda c: c["guests"]["access"].update(vmid=101),
    lambda c: c["guests"]["access"].update(ip="192.0.2.101/24"),
    lambda c: c["guests"]["access"].update(gateway="10.0.0.1"),
    lambda c: c.update(storage="bad,discard=on"),
    lambda c: c.update(iso="local:iso/../oops.iso"),
    lambda c: c["guests"]["homeserver"].update(memory=-1),
])
def test_invalid_config(mutate):
    c = config()
    mutate(c)
    with pytest.raises(ValueError):
        p.validate(c)


def test_preflight_secrets_and_missing_disk(tmp_path):
    secret = tmp_path / "pass"
    secret.write_text("test data")
    secret.chmod(0o600)
    env = {"DATA_DIR": str(tmp_path), "RESTIC_REPO_DIR": str(tmp_path),
           "RESTIC_PASSWORD_FILE": str(secret)}
    assert g.validate_paths(env) == []
    secret.chmod(0o644)
    assert any("0600" in i for i in g.validate_paths(env))
    env["BACKUP_DISK_DIR"] = str(tmp_path)
    (tmp_path / ".homeserver-backup").touch()
    assert any("non montato" in i for i in g.validate_paths(env))


def test_preflight_ports_and_mounts(tmp_path):
    data = {"services": {
        "backend": {"ports": [{"host_ip": "127.0.0.1"}]},
        "frontend": {"ports": [{"host_ip": "0.0.0.0"}]},
        "pihole": {"ports": [{"host_ip": "192.0.2.5"}]},
        "immich": {"volumes": [{"type": "bind", "source": str(tmp_path / "absent"),
                                "target": "/data"}]},
    }}
    issues = g.validate_compose(data, set())
    assert len(issues) == 4


def test_serve_only_panel_route_removed():
    original = json.loads((ROOT / "tailscale/serve.json").read_text())
    actual = json.loads((ROOT / "tailscale/serve.proxmox.json").read_text())
    del original["TCP"]["443"]
    del original["Web"]["${TS_CERT_DOMAIN}:443"]
    assert actual == original
