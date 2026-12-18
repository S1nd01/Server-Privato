# Staged native Homarr controls bridge

Not a rollout. Do not run this overlay against the Dell until the operator has
approved the cutover and verified the checklist. There are no live grants,
hostnames, certificates, secret values, retired-service deletions or launch
paths in this branch.

## Current boundary

`HOMARR_BRIDGE_ENABLED=1` substitutes a deny-by-default control policy for
FastAPI's old panel ingress on this backend instance. The underlying controllers,
Docker-gate, accounts DB, per-service checks, native roles, Restic policy and
reboot confirmation still do the work. The bridge has no Docker socket, no
global Homarr app registry, no native FastAPI session from a Homarr password,
and no API token fallback. Explicitly permitted user creation still creates a
native **standard** account only and does not pair it with Homarr.

There are two private exact HTTPS origins. Homarr serves its native app; on
that origin only `POST /__launch/proof` and its exact CORS preflight reach
this bridge. The controls origin has session GET + native password login/logout
and the bounded route allowlist in `app/homarr_bridge.py`. Configure trusted
frame and browser policies in the controls assets. Only isolated static assets
are served without a session; native API operations need native session plus
a one-use, 15-second proof for the canonical method/path/query. The fixed
private Homarr origin session API supplies native immutable ID and current
roles. Checks fail closed on mismatch, restart, unpairing or Homarr failure.
A standard user sees native assigned services, and a dual admin only gets the
declared administrative routes. This bridge never promotes native roles based
on Homarr. Native logout bumps subject generation atomically with native
session deletion. Backup writes allow init/check or backup retaining old
snapshots; forget/non-preserving backup is refused before Docker. Host reboot
requires native password and existing disabled-by-default feature flag.
A race with an already-authorized/native in-flight effect cannot be undone.
Short proofs are per-process; the overlay forces exactly one worker and no
shared global key, so restarts revoke queued proofs rather than replicating them.

## Activation prerequisites

1. Use the approved exact Alpine artifact from the reviewed candidate and its
   verified SHA and image ID. Repeat strict advisory scan at promotion. Confirm
   the pinned non-root UID, appdata ownership, single-pid runtime, tmpfs paths
   and independently generated auth/encryption key files are readable under
   the runtime UID. Choose an approved pinned Nginx image. Render Compose before
   activation; this overlay requires Compose supporting !override and !reset.
2. Follow [offline identity provisioning](../pilots/homarr/IDENTITY-PROVISIONING.md),
   with blocked ingress, writers stopped and verified backups. Bootstrap native
   Homarr admin/boards offline and prove self-enrollment and native onboarding
   are closed via the actual pinned app, including tRPC paths. Credentials are
   not duplicated from the panel. Rehearse rollback on copied data first.
3. Supply real exact certificate hosts on 443 (no placeholders) only after
   choosing private TLS topology. The proxy is HTTP **inside** a dedicated
   authenticated ingress network, with fixed Host, upstreams and filtered
   headers. Attach only the attested private TLS terminators to
   `homarr-attested-ingress` and point their fixed upstream to port 8080 there;
   no published host ports, no Funnel. One Tailscale device's default TLS name
   does not magically cover two FQDNs. Verify real support for both names and
   same-site cookies in Chromium/PWA; if not, keep this overlay inactive rather
   than weakening Host/Origin/cookie controls. Do not attach the old shared
   Tailscale network to origins and do not forward a user-editable destination.
4. Remove overlapping old panel/backend direct bindings and old Serve routes
   through a separately reviewed cutover; a Compose profile does **not** stop
   an already-running old container. Inspect all effective ACLs + grants,
   listener/publish/network membership and TLS hosts; no unauthenticated/direct
   route to either origin from LAN/tailnet/ordinary sibling container.
   Tailscale login/config access is unavailable here. The evidence linter
   does not prove live configuration. Preserve Pi-hole DNS and unrelated
   access. End-to-end test live authority from owner, viewer, unrelated peer
   and outside tailnet using the checklist; verify logout, revocation, restart,
   backups and agreement between private Host, browser Origin and actual TLS.
5. Integrate the exact supported controls assets first; this branch provides
   their route/authorization contract but not the visual controls. Service
   titles/status can be shown, but `/__launch/{sid}` intentionally denies.
   No service launch forwarder in this stack; prevent old direct-origin access
   before exposing equivalent replacement links. Keep the old UI as rollback
   until functional/browser parity and a verified rollback rehearsal exist.

Read tests in `pilots/homarr/test_native_bridge.py`: actual application and
native SQLite accounts with transient passwords, an HTTP Homarr-session fixture
matching the already-tested pinned API contract, mocked Docker/backup effects,
and a reboot flag in a temporary directory only. This does not certify real
production FastAPI+Homarr, Tailscale, Docker consequences, or application launch.
