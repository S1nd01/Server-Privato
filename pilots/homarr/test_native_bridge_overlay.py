"""Render full overlay against the stock .env sample without touching Docker runtime."""
import json
import os
from pathlib import Path
import re
import subprocess

root = Path(__file__).resolve().parents[2]
env = {
    **os.environ,
    "DATA_DIR": "/tmp/never-mount-ci",
    "HOMARR_PUBLIC_HOST": "homarr.example.test",
    "HOMARR_CONTROLS_HOST": "controls.example.test",
    "HOMARR_STAGED_IMAGE": "homarr.invalid/staged:ci-only",
    "HOMARR_PROXY_IMAGE": "nginx:alpine",
    "HOMARR_UID": "10001",
    "HOMARR_GID": "10001",
    "HOMARR_APPDATA_DIR": "/tmp/never-mount-ci/homarr",
    "HOMARR_ENCRYPTION_KEY_PATH": "/tmp/never-mount-ci/encryption",
    "HOMARR_AUTH_SECRET_PATH": "/tmp/never-mount-ci/auth",
}
# Fill required *stock* unrelated values with ephemeral inert strings. This
# test renders only; it must never pull/start an image or create bind mounts.
for name in re.findall(r"\$\{([A-Za-z0-9_]+):?\?", (root / "compose.yaml").read_text()):
    env.setdefault(name, "ci-placeholder")
config = json.loads(subprocess.check_output(
    ["docker", "compose", "--env-file", "/dev/null", "-f", "compose.yaml",
     "-f", "compose.homarr-private.yml", "config", "--format", "json"],
    cwd=root, env=env))
s = config["services"]
assert "frontend" not in s
for name in ("backend", "homarr", "homarr-proxy"):
    assert not s[name].get("ports"), name
    assert not any("/var/run/docker.sock" in str(mount) for mount in s[name].get("volumes", [])), name
assert not {"API_TOKEN", "API_TOKEN_HASH"} & s["backend"]["environment"].keys()
assert set(s["backend"]["networks"]) == {"homarr-backend", "dockerproxy_api"}
assert set(s["homarr"]["networks"]) == {"homarr-backend"}
assert set(s["homarr-proxy"]["networks"]) == {"homarr-backend", "homarr-attested-ingress"}
assert config["networks"]["homarr-backend"]["internal"]
assert config["networks"]["homarr-attested-ingress"]["internal"]
assert not {"homarr-backend", "homarr-attested-ingress"} & s["tailscale"]["networks"].keys()
