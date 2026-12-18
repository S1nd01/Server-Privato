#!/usr/bin/env bash
# Prefer released Debian updates or signed backports only. No testing/unstable.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
. /etc/os-release
[[ "$ID" = debian && "$VERSION_CODENAME" = trixie ]]
keyring=/usr/share/keyrings/debian-archive-keyring.gpg
test -r "$keyring"
cat >/etc/apt/sources.list.d/pilot-backports.sources <<EOF
Types: deb
URIs: https://deb.debian.org/debian
Suites: trixie-backports
Components: main
Signed-By: $keyring
EOF
cat >/etc/apt/preferences.d/pilot-no-mixed-suite <<'EOF'
Package: *
Pin: release n=forky
Pin-Priority: -1

Package: *
Pin: release n=sid
Pin-Priority: -1
EOF
apt-get update -o Acquire::AllowInsecureRepositories=false -o Acquire::AllowDowngradeToInsecureRepositories=false
victims=(bsdutils login mount util-linux libblkid1 liblastlog2-2 libmount1 libsmartcols1 libuuid1 dpkg libacl1 libc6 libc-bin libsqlite3-0 libsystemd0 libudev1 libtinfo6 ncurses-base perl-base)
echo '=== Before package inventory ==='
dpkg-query -W -f='${Package}\t${Version}\t${Essential}\t${Priority}\n' "${victims[@]}"
echo '=== Installed and signed candidate package versions ==='
apt-cache policy "${victims[@]}"
echo '=== Stable upgrades with no removals ==='
apt-get -y --no-remove upgrade
declare -a versions=()
for p in "${victims[@]}"; do
  installed=$(dpkg-query -W -f='${Version}' "$p")
  available=$(apt-cache madison "$p" | awk -F'|' '$3 ~ /trixie-backports\/main/ {gsub(/[[:space:]]/, "", $2); print $2; exit}')
  if [[ -n "$available" ]] && dpkg --compare-versions "$available" gt "$installed"; then
    versions+=("$p=$available")
  fi
done
if (("${#versions[@]}" > 0)); then
  printf 'Signed backports candidates: %s\n' "${versions[@]}"
  apt-get -y --no-remove -t trixie-backports install "${versions[@]}"
else
  echo 'No newer signed stable-backports builds found for any affected installed binary package.'
fi
echo '=== After package inventory ==='
dpkg-query -W -f='${Package}\t${Version}\t${Essential}\t${Priority}\n' "${victims[@]}"
echo '=== Direct shared-object linkage ==='
native=$(node -e '
  const DB=require("better-sqlite3"); const db=new DB(":memory:");
  console.error("Native runtime SQLite:",db.prepare("SELECT sqlite_version() AS version").get().version);
  const loaded=process.report.getReport().sharedObjects.find(p=>p.endsWith(".node")&&/better.*sqlite/i.test(p));
  if(!loaded)throw Error("SQLite native addon path unavailable");
  console.log(loaded);
')
test -n "$native"
ldd /usr/local/bin/node /usr/local/bin/redis-server /usr/sbin/nginx "$native" | tee /tmp/pilot-ldd
! grep -q 'not found' /tmp/pilot-ldd
rm -f /tmp/pilot-ldd
rm -rf /var/lib/apt/lists/*
