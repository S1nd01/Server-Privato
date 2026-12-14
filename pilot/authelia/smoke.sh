#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
export PILOT_STATE PILOT_UID PILOT_GID
PILOT_UID=$(id -u)
PILOT_GID=$(id -g)
PILOT_STATE=$(mktemp -d)
project="authelia-pilot-$RANDOM-$$"
compose=(docker compose --project-name "$project" -f compose.yaml)
cleanup() {
  local result=$?
  if ((result)); then "${compose[@]}" logs --no-color nginx authelia || true; fi
  "${compose[@]}" down -v || true
  rm -rf -- "$PILOT_STATE"
}
trap cleanup EXIT
mkdir "$PILOT_STATE/authelia" "$PILOT_STATE/tls"
openssl req -x509 -nodes -newkey rsa:2048 -days 1 -subj '/CN=auth.pilot.example.com' \
  -addext 'subjectAltName=DNS:auth.pilot.example.com,DNS:app.pilot.example.com' \
  -keyout "$PILOT_STATE/tls/key.pem" -out "$PILOT_STATE/tls/cert.pem" 2>/dev/null
password=$(openssl rand -hex 24)
hash=$("${compose[@]}" run --rm --no-deps authelia authelia crypto hash generate argon2 --password "$password" | awk '/^Digest: /{print $2}')
[[ "$hash" == '$argon2id$'* ]]
cat > "$PILOT_STATE/authelia/users.yml" <<EOF
users:
  pilot:
    displayname: Pilot fixture
    email: pilot@example.com
    password: '$hash'
    groups: [pilot]
EOF
cat > "$PILOT_STATE/authelia/configuration.yml" <<EOF
server:
  address: 'tcp://0.0.0.0:9091/'
log:
  level: info
authentication_backend:
  file:
    path: /config/users.yml
access_control:
  default_policy: deny
  rules:
    - domain: app.pilot.example.com
      subject: 'group:pilot'
      policy: one_factor
session:
  secret: '$(openssl rand -hex 32)'
  cookies:
    - domain: pilot.example.com
      authelia_url: https://auth.pilot.example.com:18443
      default_redirection_url: https://app.pilot.example.com:18443
storage:
  encryption_key: '$(openssl rand -hex 32)'
  local:
    path: /config/db.sqlite3
notifier:
  filesystem:
    filename: /config/notifier.log
identity_validation:
  reset_password:
    jwt_secret: '$(openssl rand -hex 32)'
EOF
"${compose[@]}" up -d
curlp=(curl --silent --show-error --noproxy '*' --cacert "$PILOT_STATE/tls/cert.pem" --resolve auth.pilot.example.com:18443:127.0.0.1 --resolve app.pilot.example.com:18443:127.0.0.1 --max-time 4)
auth=https://auth.pilot.example.com:18443
app=https://app.pilot.example.com:18443
for ((i=0;i<30;i++)); do
  if "${curlp[@]}" -f "$auth/api/health" >/dev/null 2>&1; then break; fi
  sleep 1
done
"${curlp[@]}" -f "$auth/api/health" >/dev/null
result=$("${curlp[@]}" -o "$PILOT_STATE/anonymous" -w '%{http_code} %{redirect_url}' -H 'Remote-User: pilot' -H 'X-Original-URL: https://example.com' "$app/")
[[ "$result" == "302 $auth/" ]]
if grep -q 'fixture-authelia-only' "$PILOT_STATE/anonymous"; then exit 1; fi
printf '{"username":"pilot","password":"%s","targetURL":"%s/"}' "$password" "$app" |
  "${curlp[@]}" -f -c "$PILOT_STATE/cookies" -H 'Content-Type: application/json' --data-binary @- "$auth/api/firstfactor" >/dev/null
[[ $("${curlp[@]}" -f -b "$PILOT_STATE/cookies" "$app/") == fixture-authelia-only ]]
[[ $("${curlp[@]}" -o /dev/null -w '%{http_code}' "$app/_auth") == 404 ]]
"${compose[@]}" stop authelia
code=$("${curlp[@]}" -o "$PILOT_STATE/down" -w '%{http_code}' -b "$PILOT_STATE/cookies" "$app/")
[[ "$code" == 500 || "$code" == 502 || "$code" == 503 ]]
if grep -q 'fixture-authelia-only' "$PILOT_STATE/down"; then exit 1; fi
printf 'Authelia: redirect, accesso con sessione e blocco in caso di guasto verificati.\n'
