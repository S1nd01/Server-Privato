#!/usr/bin/env bash
set -euo pipefail
# Prefer a CI runner, not the thermally constrained Dell. Remote registry only; no Docker socket or local data mount.
scanner=aquasec/trivy:0.77.0
lock=${1:?Path to digest-only images.lock.env}
count=0; failures=0
while IFS= read -r line || [ -n "$line" ]; do
 [[ -z "$line" || "$line" == \#* ]] && continue
 if [[ ! "$line" =~ ^[A-Z_]+=([a-zA-Z0-9._/-]+@sha256:[a-f0-9]{64})$ ]]; then echo 'Refused line without pinned image digest' >&2; exit 2; fi
 image=${BASH_REMATCH[1]}; count=$((count+1)); printf '\nScan %s\n' "$image"
 if ! docker run --rm --security-opt no-new-privileges:true --cap-drop ALL "$scanner" image --image-src remote --scanners vuln --severity HIGH,CRITICAL --exit-code 1 "$image"; then failures=$((failures+1)); fi
done < "$lock"
((count>0)) || exit 2
printf 'Images scanned or attempted: %d; failed security gate or scanner errors: %d\n' "$count" "$failures"
((failures==0))
