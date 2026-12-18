#!/bin/bash
set -euo pipefail
image="$1"
docker image inspect "$image" --format 'id={{.Id}} user={{json .Config.User}} healthcheck={{json .Config.Healthcheck}} entrypoint={{json .Config.Entrypoint}}'
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges:true --user 1000:1000 --tmpfs /tmp:rw,noexec,nosuid,nodev --entrypoint /bin/bash "$image" -c '
set -eu
echo "=== identities, status and installed packages ==="
id
grep -E "Cap(Eff|Prm|Bnd)|NoNewPrivs" /proc/self/status
dpkg-query -W -f="\${Package} \${Version}\n" dpkg dpkg-dev libacl1 libc6 libsqlite3-0 libsystemd0 libudev1 ncurses-bin perl-base perl-modules-5.40 util-linux wget 2>/dev/null || true
echo "=== availability of relevant optional executables and modules ==="
for cmd in dpkg-source infocmp perl wget sqlite3 mount nsenter systemd-homed setpriv; do
  command -v "$cmd" || echo "$cmd: not in PATH"
done
find /usr/lib /lib -name systemd-homed -type f -print 2>/dev/null || true
perl -MArchive::Tar -e "print qq(Archive::Tar available: ), \$Archive::Tar::VERSION, qq(\n)" 2>&1 || true
locale -a
echo "=== native SQLite module linkage ==="
find /app -type f -name better_sqlite3.node -print | while read -r p; do ldd "$p"; done
node --input-type=commonjs - << "JS"
const fs=require("node:fs"); const path=require("node:path");
for(const root of ["/app/apps/nextjs","/app"]){
  try{
    const mod=require.resolve("better-sqlite3",{paths:[root]});
    const DB=require(mod);
    const db=new DB(":memory:");
    console.log("module",mod);
    console.log("sqlite",db.prepare("select sqlite_version() as v").get());
    console.log("fts5", db.pragma("compile_options").filter(x => x.compile_options.includes("FTS5")));
    db.close(); break;
  }catch(e){console.log("resolution",root,e.message);}
}
JS
'
