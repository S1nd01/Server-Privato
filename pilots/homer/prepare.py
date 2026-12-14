"""Stage the pinned Homer release under a distinct path, never at the web root."""
import hashlib
import io
from pathlib import Path
import sys
import urllib.request
import zipfile

VERSION = "v26.11.4"
SHA256 = "2ab0519b1ce8b4cee874404699927d2784951ced31b1c147f9aae3ab34ef2db2"
URL = f"https://github.com/homer-dashboard/homer/releases/download/{VERSION}/homer.zip"


def prepare(root: Path) -> Path:
    destination = root / "homer-preview"
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with urllib.request.urlopen(URL, timeout=30) as response:
        payload = response.read(32 * 1024 * 1024 + 1)
    if hashlib.sha256(payload).hexdigest() != SHA256:
        raise ValueError("L'archivio Homer non corrisponde al digest fissato.")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if "index.html" not in archive.namelist():
            raise ValueError("Il rilascio non contiene index.html alla radice.")
        destination.mkdir(parents=True, exist_ok=False)
        archive.extractall(destination)
    (destination / "assets" / "config.yml").write_bytes(
        Path(__file__).with_name("config.yml").read_bytes()
    )
    return destination


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python pilots/homer/prepare.py <root-statico-di-prova>")
    print(prepare(Path(sys.argv[1])))
