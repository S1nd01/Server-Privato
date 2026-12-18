# Static tools image deployment candidates (not a deployment)

The disposable workflow builds amd64 repacks using the verified official application
asset digests, pinned Nginx runtime, and exact signed Alpine package versions.
Alpine may remove superseded package versions; if a rebuild can no longer resolve
a pin, update it explicitly and rerun the gates before release.

Each successful job uploads the same Docker archive that Trivy scanned, plus
`BUILD-INFO.txt` (source and runtime, image ID, tag, platform, scanner, package
versions) and a SHA256 manifest. The ordinary GitHub Actions artifact expires
after 14 days. Nothing is pushed to a registry.

Before any approved deployment, download and extract the chosen artifact to a
clean directory and verify it using `sha256sum -c SHA256SUMS`. Confirm the archive
and runtime still pass the current vulnerability gate, then `docker load -i`
the archive and compare the loaded image ID with `BUILD-INFO.txt`. Bind only to
the intended private interface; do not activate or replace any service merely
because an artifact exists. The smoke checks asset delivery, not all browser
features or JavaScript source dependencies.
