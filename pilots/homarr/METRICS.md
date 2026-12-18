# Read-only monitoring pilot

The existing Homarr private boards embed a same-site widget. It reads the
existing panel's read-only API shape; it does not talk to Docker directly or
receive a Beszel or Uptime Kuma admin key. Refresh is explicit; local chart
history is capped at 12 samples, never stored, and wiped on login/logout. It
is not a historical archive or background poller. Text and accessible SVG
display CPU and RAM, using no external scripts or styles.

- Viewer sees statuses for already-assigned services via `GET /api/services`.
- Admin sees statuses and CPU/RAM via admin-authorized `GET /api/stats`.
- Homarr board permission and the backend session remain separately enforced.
  An iframe URL is not an entitlement. The status UI uses text-only labels;
  no upstream credentials, full backend records, host paths or IDs appear.
- Playwright runs a real Homarr 2.16 image and disposable browser sessions,
  with production auth code and synthetic metric/API data. No production
  endpoints or Docker stats are accessed. It tests charts and statuses,
  admin/viewer separation, denial of a direct viewer stats request and
  removal of displayed data on logout. The parent iframe CSP is preserved.

If longer history is needed later, Beszel's documented Homarr integration
offers charts, but requires account credentials. Do not select a global
Beszel admin. Uptime Kuma can provide coarse status from a dedicated,
sanitized status page, not an unrestricted public status catalog. Neither is
needed for this pilot. See [Beszel integration](https://homarr.dev/docs/integrations/beszel/)
and [Uptime Kuma integration](https://homarr.dev/docs/integrations/uptime-kuma/).

## Refresh policy

Keeping charts manual is intentional: the existing metrics cache lives for
four seconds. On a miss, the backend probes each catalog container through a
four-worker pool; host and per-container values are computed together even
though the embedded CPU/RAM charts use only host fields. The first Docker CPU
sample can wait about one second per running container. A 60-second timer
would therefore trigger a cold, full scan on each tick for a visible admin
tab. Browser cancellation would not reclaim already-started probes.

Each manual refresh revalidates the session through the backend, disables the
button while a request is active and keeps at most 12 samples per chart. Logout
invalidates results in flight and removes displayed data. For historical charts, prefer the existing Beszel history through an
explicitly scoped, read-only integration, not a global administrator key.
If that scope cannot be verified, keep it off rather than installing another
service or polling the full stats route. For future lightweight refresh, test one refresh per minute
only while visible, cancellation on logout/background and role revalidation;
do not re-enable polling over the existing full-container stats route.
