# Homarr Alpine amd64 gated candidate (GitHub CI only)

Sources: pinned Homarr c2a11834, official musl compatibility extractor, compact
GUI pilot f454e1b and immutable synthetic identity/private ingress pilot
3145987, management parity 0b6786e and provisioning 7e0c64a. Custom OCI wrapper, not the upstream container release. Signed
stable Alpine packages, pinned Alpine base/Node/Redis OCI sources, patched
DOMPurify and ws, no bundled npm/yarn, and real package metadata retained.

The workflow saves the amd64 software-only image before any test state is
created, removes the local tag, and loads the archive back. It verifies the
same config hash, then uses that exact loaded image for restricted Chromium,
native launch/controls/metrics/identity, namespace/peer isolation and
recreation tests. Both the loaded image and separately tracked Redis donor
must pass strict raw Trivy HIGH/CRITICAL without waivers. Upload happens only
after all steps pass. ZIP contents include the inner Docker tar.gz, SHA256SUMS,
image ID, package versions, SBOMs, raw Trivy reports and provenance.

The config hash in IMAGE-ID.txt is not an OCI registry manifest digest.
SHA256SUMS supplies the archive's distinct exact transport hash. The gzip
header and source timestamp are normalized; archive reload is tested. Separate
future builds can differ as signed distro indexes update, so do not substitute
a rebuilt file for the tested one.

No real ingress, account data, credentials, backup volumes or Dell access.
Full existing panel parity and live restore/ingress are separate rollout
gates; a green upload does not authorize deployment.
