#!/usr/bin/env bash
# Build the exact Homarr source release instead of hot-swapping packages in compiled bundles.
set -euo pipefail
upstream="$1"
patcher="$(realpath "$(dirname "$0")/harden-upstream.py")"
version=c2a11834bd411e8fc962be6d7a4ad6ee4f430770
git clone --quiet --depth 1 --branch v2.16.0 https://github.com/homarr-labs/homarr.git "$upstream"
cd "$upstream"
test "$(git rev-parse HEAD)" = "$version"
node <<'JS'
const fs = require("node:fs");
const filename = "package.json";
const pkg = JSON.parse(fs.readFileSync(filename, "utf8"));
if (pkg.workspaces.catalog.ws !== "8.21.0" || pkg.overrides["dompurify@<3.4.17"] !== "3.4.17") {
  throw Error("Unexpected upstream dependency configuration");
}
pkg.workspaces.catalog.ws = "8.23.0";
delete pkg.overrides["dompurify@<3.4.17"];
pkg.overrides.dompurify = "3.5.0";
fs.writeFileSync(filename, JSON.stringify(pkg, null, 2) + "\n");
JS
bun_image=oven/bun:1.4.5-debian@sha256:3dddea58e1f8f2240eca906b023fedb944f9a8352515a35309fd0c879fe00aaa
docker run --rm --user "$(id -u):$(id -g)" -e BUN_INSTALL_CACHE_DIR=/tmp/bun-cache \
  -v "$PWD:/app" -w /app "$bun_image" bun install --lockfile-only --ignore-scripts
grep -Fq 'sha512-LYC0ZkE8P1V42JsRYTwMdme/2ET8SpOc5AA2eOFjP/IadvRd2fwiT4TVz5vkfy0XUx12aS2UaRkTnfVPNOv9vw==' bun.lock
grep -Fq 'sha512-wCkmX8QMOrKjgO8HW2WyDbTSGeqkocxgDzS9iR79rEAexty6/2qzilx3Ag8Tqf9ykop3irLKle0MtVn5qjVnoQ==' bun.lock
python3 "$patcher" "$PWD"
docker build --pull --tag homarr-hardened:ci .
