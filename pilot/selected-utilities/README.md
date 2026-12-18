# Selected utilities: isolated deployment candidate

This candidate contains IT Tools, Excalidraw and Vikunja only. No service is
activated by the import script. Homarr and any private reverse proxy are
intentionally separate; no public host ports, Docker socket or
shared application network are added. The optional loopback file makes each
service reachable to a reverse proxy running on the Docker host. It does not
grant access from Tailscale or other machines. A containerized proxy needs a
deliberate private network attachment design before use.

The static images are exact amd64 artifacts from run [50323236492](https://github.com/S1nd01/Server-Privato/actions/runs/50323236492);
both expire Jan 1, 2027 at about 15:10 UTC. No build on the Dell is necessary.
With a read-only Actions token, `bash import.sh` verifies the artifact ZIP
digest, its SHA256SUMS, build commit, zero-finding gate, loaded image ID and
platform. Load/pull and start only after production approval and verification
that loopback ports do not conflict. Do not copy test secrets or workflows.

Set a private `VIKUNJA_PUBLIC_URL` matching actual access and an independent
strong `VIKUNJA_SECRET` outside Git. Otherwise Compose fails closed. Registration
is disabled. Create designated users using Vikunja's interactive CLI only;
never put production passwords in command arguments. Set `VIKUNJA_DATA_DIR` to a dedicated private directory with both `db` and
`files` subdirectories already owned by container UID 1000 (mode 0750), and
permission to traverse the parent. Preserve both on restart or restore. The
optional loopback overlay lets each bridge route to the host without joining
it to other application networks; it does not enforce browser egress. Cloud
Excalidraw collaboration is not part of this candidate;
local editor asset delivery is checked, not all browser features. Non-application
browser egress (fonts, collaboration, links) should be reviewed separately if needed.
