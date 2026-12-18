# Pi-hole DNS on a stable private tailnet route

This is a staged, opt-in overlay. It changes no current DNS settings, published
ports, Pi-hole data, Unbound configuration, Tailscale Serve, or Funnel. It adds
a fixed Pi-hole address on the existing tools bridge and derives exactly that
address's advertised /32. Tailscale stays on tools and does **not** join the
isolated DNS/Unbound network. Do not add a public DNS listener.

The stock tools bridge is `10.89.16.0/27`. The generic candidate
`PIHOLE_TOOLS_IPV4=10.89.16.30` is not guaranteed free on any actual server.
Confirm the existing host route, Docker bridge, IPAM/gateway and endpoint
ownership, and check the full tailnet for overlap before use. This overlay does
not alter bridge IPAM or reserve space in Docker's dynamic allocation range.
Reserve the address operationally, never assign it elsewhere; rerun preflight
immediately before any recreation and recheck during rollout. Compose should
fail on allocation collision; do not force it or recreate the tools network
to make the check pass. No actual deployed DNS/IP or personal identities
belong in Git.

## Staged rollout (requires operator approval and local fallback access)

1. Record the current DNS, routes, grants, LAN bindings and prior Compose
   arguments locally. Keep a working AdGuard resolver as-is. Do not change
   Override DNS servers, split DNS or Pi-hole upstream for this migration.
   `PIHOLE_DNS_BIND` remains the same private LAN/host address, with both
   UDP/TCP 53; `PIHOLE_WEB_BIND` must remain loopback and web 8053 unchanged.
   Do not publish any additional DNS or Unbound port.
2. Select the free tools IP and optionally set `TS_DNS_EXTRA_ROUTES` to a
   **comma-prefixed** list of unrelated and individually approved routes to keep,
   e.g. `TS_DNS_EXTRA_ROUTES=,192.0.2.0/24` (documentation only).
   The overlay supersedes base `TS_ROUTES`; do not lose unrelated routes.
   You may temporarily retain a prior route **only** if it is still safe,
   verified and outside tools. Do not carry a stale address within tools or
   expose its potential new owner; if it cannot be retained, account for its
   early withdrawal and keep working AdGuard in service for the transition.
   Run `python3 src/scripts/pihole_tailnet_dns_preflight.py`, adding
   `--retire <previous-CIDR>` once per deliberately removed route.
   That flag only documents prior route subtraction for validation; it runs
   no mutations. `--config-only` does not inspect live occupancy and is not
   sufficient for rollout. If your active Compose stack has extra overrides,
   do not assume this two-file procedure represents that stack; review and
   rerender all active inputs before proceeding.
3. In the actual tailnet policy, add scoped **UDP 53 and TCP 53 only** grants
   from the real owner and authorized member identities/groups to the new
   Pi-hole /32. Do not grant whole-subnet or arbitrary-port access. Effective
   grants and legacy ACLs are additive; confirm no broad allow accidentally
   permits other tools addresses or direct Pi-hole web/admin. Run network tests
   for allowed DNS and for unrelated peers denied, and for denied other
   ports. If global DNS override applies to every client, check **every intended
   client identity** can use at least the intended resolver; otherwise target
   the DNS policy appropriately rather than breaking those clients' resolution.
4. In a maintenance window, retain a LAN/local session: scoped recreation
   of Pi-hole (brief LAN DNS interruption) and Tailscale (brief private
   ingress interruption) is required when their configuration changes.
   After preflight and explicit approval, use the same project with
   `docker compose -f compose.yaml -f compose.pihole-tailnet-dns.yml up -d --no-deps pihole tailscale`.
   Verify assigned tools IP, original private DNS/Unbound attachment and
   LAN/loopback listeners. Approve the exact new subnet route in Tailscale
   admin; advertised does not mean approved or accepted on a Linux client.
   Verify the signed-in devices have accepted the new route where required.
5. **Before changing the nameserver**, test the exact candidate from a normal
   allowed tailnet peer (not only using the host or Docker network): plain DNS
   UDP and TCP, known Pi-hole-local test record or logs to prove which resolver
   answered, recursive/cache and filtered-name checks, plus continued access
   to local LAN DNS. From an unrelated tailnet peer and outside tailnet,
   verify private DNS does not connect; validate direct web/admin and other
   tools IPs aren't reachable via the new route. Separately verify existing
   private Pi-hole web access behaves exactly as intended. If any check fails,
   stop without switching nameserver.
6. Replace the stale global nameserver entry with the verified new address,
   retaining working AdGuard during validation. Check both default OS DNS and
   explicit queries across representative allowed clients, reconnects, and
   logs. Different resolvers may be queried in parallel or in OS-defined
   order; the AdGuard entry is **not** deterministic fallback and can answer
   queries that Pi-hole does not. For Pi-hole-only filtering consider removing
   AdGuard only after approval, steady-state checks and out-of-band recovery;
   if the Dell, Pi-hole or subnet router is down, there will be no redundant
   DNS under override. A second independent resolver with equivalent policy
   is the better availability design. Once unused, retire the previous route,
   its approval and its narrow grant, avoiding other current clients.

## Rollback

If validation fails, keep or restore **known working** AdGuard DNS first to
avoid stranding clients. Do not restore the known stale resolver just because
it was in the old settings. Confirm resolution from a peer before withdrawing
the new resolver. From the local maintenance session, roll back the Compose
arguments to the recorded prior stack for Pi-hole/Tailscale (same volumes and
LAN bindings), retire only the new route/approval/grant after unused, and
verify LAN DNS, existing private web/Serve and fallback DNS. Keep the old
stale route unapproved unless independently verified and intentionally needed.
No whole-stack down or network deletion.

CI covers full rendered Compose consistency, stale-route review/mismatch,
occupied/gateway/reserved/host-route negative cases, loopback web/preserved
LAN DNS and no Tailscale attachment to private DNS. Disposable bridge test
queries a synthetic DNS listener on UDP and TCP from tools only with no
published ports. It does **not** exercise your Pi-hole, Tailscale connection,
client routes, grants, DNS override or actual AdGuard.

Primary references: [Tailscale grants syntax](https://tailscale.com/docs/reference/syntax/grants),
[DNS resolver behavior](https://tailscale.com/docs/reference/dns-in-tailscale),
[subnet routers](https://tailscale.com/docs/features/subnet-routers).
