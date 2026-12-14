#!/bin/sh
set -eu
[ "${HOST_PILOT_TAILSCALE_MODE:-off}" = manual ] || {
    echo 'Serve requires the manually enrolled pilot node.' >&2
    exit 64
}
ts() { tailscale --socket=/run/host-tailscale/tailscaled.sock "$@"; }
ts status --json | python -c '
import json, sys
status = json.load(sys.stdin)
node = status.get("Self") or {}
name = node.get("DNSName", "").rstrip(".")
if (
    status.get("BackendState") != "Running"
    or not name.startswith("homeserver-pilot.")
    or not name.endswith(".ts.net")
):
    sys.exit("Refusing to configure Serve outside the enrolled homeserver-pilot node.")
'
# These proxy only loopback services over tailnet HTTPS. No Funnel, DNS routes,
# subnet routing, SSH, advertising of exit nodes, or access to the Docker socket.
ts serve --yes --bg --https=443 http://127.0.0.1:80
ts serve --yes --bg --https=8096 http://127.0.0.1:8096
ts serve --yes --bg --https=2586 http://127.0.0.1:2586
ts serve --yes --bg --https=2283 http://127.0.0.1:2283
ts serve --yes --bg --https=8384 http://127.0.0.1:8384
ts serve status
