"""Initialize a synthetic Syncthing instance without discovery, peers or shares."""
import os
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET

home = Path("/var/lib/host-sync")
config = home / "config.xml"
os.umask(0o077)
if not config.is_file():
    password_path = Path("/run/host-sync/password")
    password = password_path.read_text().removesuffix("\n")
    if len(password) < 16 or "\n" in password:
        raise SystemExit("Set HOST_PILOT_SYNC_PASSWORD to a single line of at least 16 characters")
    subprocess.run(
        ["syncthing", "generate", "--home", str(home), "--gui-user", "pilot", "--gui-password", "-"],
        input=password + "\n", text=True, check=True,
    )
    password_path.unlink()

tree = ET.parse(config)
root = tree.getroot()
options = root.find("options")
gui = root.find("gui")
if options is None or gui is None or not gui.findtext("user") or not gui.findtext("password"):
    raise SystemExit("Pilot Syncthing requires an authenticated GUI")
for key, value in {
    "globalAnnounceEnabled": "false", "localAnnounceEnabled": "false",
    "relaysEnabled": "false", "natEnabled": "false", "urAccepted": "-1",
    "autoUpgradeIntervalH": "0", "crashReportingEnabled": "false",
    "announceLANAddresses": "false",
}.items():
    field = options.find(key)
    if field is None:
        field = ET.SubElement(options, key)
    field.text = value
for node in options.findall("listenAddress"):
    options.remove(node)
ET.SubElement(options, "listenAddress").text = "tcp://127.0.0.1:22000"
for node in root.findall("folder"):
    root.remove(node)

# Pilot configuration is regenerated atomically; production state is not mounted.
with tempfile.NamedTemporaryFile(dir=home, prefix="config.", delete=False) as tmp:
    tree.write(tmp, encoding="utf-8", xml_declaration=True)
    name = tmp.name
os.replace(name, config)
env = os.environ.copy()
env.pop("HOST_PILOT_SYNC_PASSWORD", None)
os.execvpe("syncthing", ["syncthing", "serve", "--home", str(home), "--no-browser",
                        "--no-restart", "--no-upgrade", "--gui-address", "0.0.0.0:8384"], env)
