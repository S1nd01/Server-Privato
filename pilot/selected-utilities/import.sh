#!/usr/bin/env bash
# Fetch only the exact disposable CI artifacts. No services started.
set -euo pipefail
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
repo=https://api.github.com/repos/S1nd01/Server-Privato/actions/artifacts
: "${GH_TOKEN:?Supply a GitHub token with read-only Actions access}"
commit=70d82b347544fda49d409757d8e30705abe94300
for entry in 'it-tools 17238561733 370eb93b050d50689209ec8f5a64a03136367f2228f5b027edd530f54971e14e' 'excalidraw 17239410259 079d5cf3bde8912e39be45f6a0ac9921442168b60599c4caf6c40c2f4016c3f7'; do
  read -r name id ziphash <<<"$entry"
  dir="$tmp/$name"
  mkdir "$dir"
  curl -fsSL --max-time 120 -H "Authorization: Bearer $GH_TOKEN" -H 'Accept: application/vnd.github+json' "$repo/$id/zip" -o "$dir/artifact.zip"
  printf '%s  %s\n' "$ziphash" "$dir/artifact.zip" | sha256sum -c
  (cd "$dir"
    unzip -q artifact.zip
    sha256sum -c SHA256SUMS
    grep -Fx "commit=$commit" BUILD-INFO.txt
    grep -Fx 'gate=HIGH,CRITICAL; exit-code=1; no exclusions' BUILD-INFO.txt
    expected=$(sed -nE "s/^image_id=(sha256:[a-f0-9]{64}) platform=linux\/amd64 image_tag=$name:pilot$/\1/p" BUILD-INFO.txt)
    test -n "$expected"
    docker load -i "$name-amd64.tar"
    test "$(docker image inspect "$name:pilot" --format '{{.Id}}')" = "$expected"
    printf 'Verified %s image %s\n' "$name" "$expected"
  )
done
