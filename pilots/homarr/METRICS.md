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
