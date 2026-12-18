#!/usr/bin/env bash
set -euo pipefail
d="$RUNNER_TEMP/homarr-candidate-artifact"
tag=homarr-alpine:ci
id() { docker image inspect --format '{{.Id}}' "$tag"; }
cd "$d"
case "${1:?}" in
  save)
    iid=$(id)
    [[ "$iid" =~ ^sha256:[0-9a-f]{64}$ ]]
    [[ "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$tag")" = linux/amd64 ]]
    docker save "$tag" | gzip -n > homarr-alpine-amd64.tar.gz
    docker image rm "$tag" >/dev/null
    if docker image inspect "$tag" >/dev/null 2>&1; then exit 1; fi
    gzip -dc homarr-alpine-amd64.tar.gz | docker load
    [[ "$(id)" = "$iid" ]]
    docker tag "$tag" homarr-hardened:ci
    printf '%s\n' "$iid" > IMAGE-ID.txt
    docker run --rm --entrypoint apk "$tag" info -v | sort > RUNTIME-APK.txt
    docker run --rm --entrypoint apk homarr-alpine-redis-origin:ci info -v | sort > REDIS-DONOR-APK.txt
    {
      printf 'Upstream commit: c2a11834bd411e8fc962be6d7a4ad6ee4f430770\n'
      printf 'Candidate source: %s\n' "$GITHUB_SHA"
      printf 'CI run: %s/%s/actions/runs/%s\n' "$GITHUB_SERVER_URL" "$GITHUB_REPOSITORY" "$GITHUB_RUN_ID"
      printf 'Platform: linux/amd64\nImage ID (config hash, not registry digest): %s\n' "$iid"
      printf 'Software image only; no test account database, secrets or host data.\n'
      printf 'Verify SHA256SUMS then load; fresh builds may vary with refreshed signed apt/apk indices.\n'
    } > VERIFY.txt
    ;;
  verify)
    [[ "$(id)" = "$(cat IMAGE-ID.txt)" ]]
    python - <<'PY'
import json
from pathlib import Path
images=json.loads(Path("IMAGE-PROVENANCE.json").read_text())
for position, prefix in enumerate(("RUNTIME", "REDIS-DONOR")):
    report=json.loads(Path(prefix+".TRIVY.json").read_text())
    assert report["Metadata"]["ImageID"] == images[position]["Id"]
    assert report["Results"] and any(r.get("Class")=="os-pkgs" for r in report["Results"])
    findings=[v for r in report["Results"] for v in (r.get("Vulnerabilities") or [])]
    assert not findings, (prefix,findings)
    sbom=json.loads(Path(prefix+".cdx.json").read_text())
    assert sbom["bomFormat"]=="CycloneDX" and sbom["components"]
    print(prefix+": exact image, 0 HIGH / 0 CRITICAL, SBOM present")
PY
    LC_ALL=C sha256sum *.json *.txt homarr-alpine-amd64.tar.gz > SHA256SUMS
    sha256sum -c SHA256SUMS
    ;;
  *) exit 2;;
esac
