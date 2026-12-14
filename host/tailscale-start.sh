#!/bin/sh
set -eu
umask 077
case "${HOST_PILOT_TAILSCALE_MODE:-off}" in
    off) exit 0 ;;
    # Never load an existing identity during the offline smoke test.
    offline) state=mem: ;;
    manual) state=/var/lib/host-tailscale/tailscaled.state ;;
    *) echo "Invalid HOST_PILOT_TAILSCALE_MODE" >&2; exit 64 ;;
esac
exec tailscaled --tun=userspace-networking \
    --no-logs-no-support \
    --socket=/run/host-tailscale/tailscaled.sock \
    --statedir=/var/lib/host-tailscale \
    --state="$state"
