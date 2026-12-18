# Operator preflight: Homarr identity and private ingress

Candidate only. No production wiring or policy was changed. The production auth
storage contract inspected on pc-linux is src/backend/app/accounts.py:
`/data/panel/accounts.sqlite3` in the container (confirm actual mounted path),
with `users(id, username, password, role)`, `grants` and `sessions`. The native
backend enables SQLite FK cascades on every connection. Keep its original
auth, grants and role checks; only the role-intersection launcher should read
the identity bridge. Never substitute a bridge proof for a native API check.

## Offline migration and identities

1. Block pilot ingress. Confirm exact panel/Homarr DB mounts and running versions;
   require pinned compatible Homarr schema. Stop both application writers for
   pairing, migration and rollback; stop all launcher processes before restoring.
   Take a private mode-0600 offline snapshot of each native database (including
   consistent SQLite WAL state) and the matching Homarr encryption key by the
   existing tested secret backup procedure. Never upload snapshots, hashes,
   encryption keys or identity IDs to GitHub; password hashes remain exclusively
   in each application's native database and its private backup.
2. Run `python pilots/homarr/provision_identity.py --db /absolute/accounts.sqlite3 audit`
   and run `migrate` without `--apply`. Existing DB only, no passwords or PII in
   audit output. `snapshot /private/new-file.sqlite --apply` uses SQLite backup,
   refuses overwrites, and creates a private copy. Validate it in a disposable
   directory. With writers still stopped, run `migrate --apply` then `audit`.
3. Create Homarr identities individually via the native operator process, not
   public registration. The operator verifies account ownership separately in
   each app and positively identifies its native immutable Homarr ID and legacy
   numeric panel ID on-device. Use `subject <panel-id>` to get the stable UUID
   (output stays local; don't copy usernames or passwords). Inspect/dry-run
   `pair <subject-uuid> --homarr-db /private/homarr.sqlite --homarr-id <exact-id>`.
   Verify the selected user/role correspondence, then repeat with `--apply`.
   No username inference, no password or hash transfer, no equivalent admin
   role assignment: runtime still needs both native roles. After new panel
   accounts exist, rerun the offline idempotent migration to allocate their
   subjects before explicit pairing.
4. `revoke <subject-uuid> --apply` disables issuance and bumps generation in a
   single DB transaction. Restart bridge processes on emergency shutdown to
   discard outstanding in-memory proofs. Removing a native account should
   immediately deny its live session; on any Homarr deletion, revoke the
   associated panel binding before deletion as there is no cross-database
   foreign key. Never re-use/import a former native Homarr immutable ID;
   confirm deletion/recreation actually produces a different ID on the pinned
   build. The tool intentionally does not reactivate or remap revoked bindings.
5. Rollback: disable private ingress and stop both apps/launcher. Prefer the
   original panel on the *current* DB (additive tables do not require downgrade)
   when safe. If corruption requires restore, run `stage-restore /private/new.sqlite --apply`
   against the verified private snapshot. It refuses overwrite, clears panel
   sessions, disables all copied bindings and increments generations, so an
   old backup cannot restore Homarr access. Review checksum, owner/mode, grants,
   app compatibility and loss of post-snapshot writes including security changes
   with the operator before any manual volume swap. Verify Homarr's native
   sessions separately or rotate them when its DB is restored. Restore never
   automatically restarts or reopens ingress. Re-enabling the bridge from that
   recovery state needs explicit audited recovery/reprovisioning, not automatic
   reactivation. This tool cannot make an HTTP side effect atomic with a revoke.

## Authoritative private ingress checks (must pass before enabling)

- Inspect the actual Serve and Funnel state on the correct Tailscale device,
  e.g. `tailscale serve status --json`, `tailscale serve get-config --all`,
  and `tailscale funnel status --json`. Record actual exact FQDNs, certificate
  validity from peers without insecure TLS flags, and path/upstream correspondence.
  No Funnel, wildcard certificate exception, fallback vhost or arbitrary proxy
  destination. Do not assume the two-host browser cookie context works with
  ts.net; test both exact certificate hosts in actual Chromium/PWA. If not,
  keep disabled and redesign topology rather than weakening cookie controls.
- In tailnet admin, check the **full effective policy** including grants,
  legacy ACLs, shared nodes/subnet advertising and posture. Permission union is
  additive; any broader rule permitting a backend port defeats isolation.
  Add authoritative policy accept/deny tests using real named identities and
  node/tag selectors. Owner and authorized viewer may reach the intended private
  HTTPS port only; an unrelated tailnet identity must not. Restrict direct app
  and origin ports for all peers, admin routes for viewers at the application
  gateway, and preserve unrelated DNS (including Pi-hole). Do not use invented
  principals or replace the tailnet policy from this branch.
- List host listeners (including IPv6), actual Docker host port bindings/network
  membership, routes, every proxy/Serve binding and LAN entry. Production
  origins should not publish host ports at all; constrain proxy-to-origin
  networking and verify an unrelated container and LAN host cannot connect.
  Reject wrong HTTP Host; use fixed upstream addresses and sanitized forwarding
  and allow only expected routes. Preserve native auth and cookie protections.
- End-to-end from owner, viewer, ungranted tailnet identity and outside tailnet:
  verify valid TLS host and exact expected pages; owner administers where
  intended, viewer cannot; anonymously start sign-in only, privileged
  operations denied; signup not allowed; all direct-origin/alternate port,
  other host and unlisted route probes fail. Test logout/revocation and restart.
- If desired, fill a private operator evidence manifest and run
  `python pilots/homarr/check_ingress_evidence.py manifest.json`. It accepts
  two distinct exact HTTPS origins on 443 (`origins.homarr` and
  `origins.controls`), `tls_validated:true`, `funnel:false`, and the exact
  network and peer matrix fields tested in `test_provision_identity.py`.
  It **only lints declared results**, never queries the tailnet, proves
  certificate/ownership, or replaces authoritative policy and peer tests.
  Keep the evidence locally and redact addresses/identifiers in shared reports.

Primary references: [Serve](https://tailscale.com/docs/reference/tailscale-cli/serve),
[Funnel](https://tailscale.com/docs/reference/tailscale-cli/funnel),
[grants and policy tests](https://tailscale.com/docs/features/access-control/grants/grants-explained),
[SQLite backup](https://sqlite.org/backup.html).
