"""Apply a small, checked runtime-only overlay to the pinned Homarr source checkout."""
from pathlib import Path
import sys

root = Path(sys.argv[1])
def replace(path, old, new):
    p = root / path
    body = p.read_text()
    if body.count(old) != 1:
        raise ValueError(f"Unexpected upstream text in {path}: {old[:80]}")
    p.write_text(body.replace(old, new))


replace("Dockerfile", "# Keep wget for existing health-check overrides from Alpine-based deployments.\n", "")
replace("Dockerfile", "util-linux openssl wget", "util-linux openssl")
replace("Dockerfile", 'ENTRYPOINT ["/app/entrypoint.sh"]', """RUN mkdir -p /appdata /app/apps/nextjs/.next/cache /run/nginx && \\
    chown 10001:10001 /appdata && chmod 0700 /appdata
USER 10001:10001
ENTRYPOINT ["/app/entrypoint.sh"]""")
replace("apps/websocket/src/main.ts", "  port: 3001,", '  port: 3001,\n  host: "127.0.0.1",')
# Next's locale middleware normalizes 127.0.0.1 to localhost; use the same
# symbolic loopback host at the listener to avoid an HTTPS self-proxy.
replace("scripts/run.sh", "export HOSTNAME=0.0.0.0", "export HOSTNAME=localhost")
replace("scripts/run.sh", "--max-semi-space-size=4 ", "--dns-result-order=ipv4first --max-semi-space-size=4 ")
replace("scripts/run.sh", "--protected-mode yes &", "--protected-mode yes --bind 127.0.0.1 &")
replace("scripts/run.sh", "export AUTH_SECRET=$(openssl rand -base64 32)", """if [ -z "${AUTH_SECRET:-}" ]; then
    AUTH_SECRET=$(openssl rand -base64 32) || exit 1
fi
export AUTH_SECRET""")
# Rootfs cannot be written; keep all nginx ephemeral state under one private tmpfs.
run = root / "scripts/run.sh"
body = run.read_text()
start = body.index("export NGINX_USER=''")
end = body.index("NGINX_PID=$!", start)
body = body[:start] + """mkdir -p /run/nginx || exit 1
umask 077
envsubst '${NGINX_LISTEN_IPV6} ${NGINX_TRUSTED_PROXIES} ${HOMARR_REQUEST_IDENTITY_SECRET}' \\
    < /etc/nginx/templates/nginx.conf > /run/nginx/nginx.conf || exit 1
nginx -e stderr -c /run/nginx/nginx.conf -t || exit 1
nginx -e stderr -c /run/nginx/nginx.conf -g 'daemon off;' &
""" + body[end:]
run.write_text(body)
replace("nginx.conf", "${NGINX_USER}", "pid /run/nginx/nginx.pid;\nerror_log stderr;")
replace("nginx.conf", "    ${NGINX_PROXY_TEMP_DIRECTIVE}", """    access_log /dev/stdout;
    client_body_temp_path /run/nginx/client_body;
    proxy_temp_path /run/nginx/proxy;
    fastcgi_temp_path /run/nginx/fastcgi;
    uwsgi_temp_path /run/nginx/uwsgi;
    scgi_temp_path /run/nginx/scgi;""")
(root / "scripts/entrypoint.sh").write_text("""#!/bin/sh
set -eu
umask 077
[ "$(id -u)" -eq 10001 ] && [ "$(id -g)" -eq 10001 ] || { echo "Invalid worker identity" >&2; exit 1; }
for file_var in $(env | sed -n 's/^\\([A-Z][A-Z_0-9]*_FILE\\)=.*/\\1/p'); do
    target_var=${file_var%_FILE}
    case "$target_var" in
      SECRET_ENCRYPTION_KEY|AUTH_SECRET|AUTH_OIDC_CLIENT_SECRET|AUTH_LDAP_BIND_PASSWORD|REDIS_PASSWORD|DB_URL) ;;
      *) echo "Unsupported secret-file setting: $file_var" >&2; exit 1 ;;
    esac
    file_path=$(printenv "$file_var")
    [ -n "$file_path" ] && [ -f "$file_path" ] && [ -r "$file_path" ] || {
        echo "Unreadable secret-file setting: $file_var" >&2; exit 1; }
    raw=$(cat "$file_path") || exit 1
    value=$(printf '%s' "$raw" | tr -d '\\r\\n')
    [ -n "$value" ] || { echo "Empty secret-file setting: $file_var" >&2; exit 1; }
    export "$target_var=$value"
done
case "${SECRET_ENCRYPTION_KEY:-}" in
  ''|*[!0-9a-fA-F]*) echo "Invalid encryption key" >&2; exit 1 ;;
esac
[ "${#SECRET_ENCRYPTION_KEY}" -eq 64 ] || { echo "Invalid encryption key length" >&2; exit 1; }
for work in /appdata /tmp /run/nginx /app/apps/nextjs/.next/cache; do
    [ -d "$work" ] && [ -w "$work" ] || { echo "Runtime path not writable: $work" >&2; exit 1; }
done
exec "$@"
""")
