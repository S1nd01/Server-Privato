# Immutable Homarr + panel identity and private ingress pilot

This is a synthetic CI experiment. The mapping is operator provisioned, one-to-one
between a Homarr database ID and a never-reused random panel subject. Provisioning
by a script that infers or reconciles equal usernames is prohibited. Account
renames retain identity; deletion cascades even if SQLite later reuses the exact
integer ID. Unpaired, revoked or legacy token-only identities get no grant.
The tables live in the pilot's separate panel DB; they are not yet a production
schema migration or a public registration endpoint.

All proof types (operation, launch, arrival) are bounded to 15 seconds, one
operation or service, and one use. The Homarr token is kept in bounded process
memory only, not copied into proof JSON, URLs, logs or the panel session; it is
needed to ask the fixed local Homarr session endpoint again. The backend checks
the active binding, session, role and generation on use, revalidates the live
Homarr session/current role, and checks panel again immediately before granting.
Panel logout increments that account's proof generation. This may invalidate
other short proofs for the same account, but avoids granting on a raced relogin.
Native Homarr logout revokes the underlying database session. The last check is
not an atomic transaction with a production action or an upstream response.

CI binds Homarr origin to loopback only, uses literal upstream targets, rejects
known signup paths at the proxy, strips client forwarded metadata at ingress,
and uses seeded fixture accounts. No arbitrary destination, no registration,
no application credentials are transported between origins. This tests matching
HTTPS host boundaries and an isolated runner, not the live tailnet.

Before any rollout: require a separately approved existing private tailnet and
authoritative user/group-to-device/port grants (default deny, remove broader
overlapping ACLs), no Funnel, HTTPS certificates for the exact entry hostnames,
explicit same-site cookie review, and no competing direct service port, host
binding, LAN route, or untrusted container network path. Test owner, standard
user, anonymous, wrong host, wrong port and direct-origin denial from an ordinary
tailnet peer. For same host/port multiple HTTP paths, the reverse proxy must
enforce the route-level policy; a network grant alone cannot. Keep native app
authentication and revoke paths. Bootstrap admin offline only, audit actual
native account-provisioning routes/providers, and disable self-enrolment before
opening ingress. Back up the DB and verify migrations, rollback, scoped binding
administration and certificate handling without production credentials in CI.
