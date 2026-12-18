"""Assert hardening controls and verify Homarr credentials/board after recreation."""
import json
from pathlib import Path
import sys

if sys.argv[1] == "--persisted":
    from playwright.sync_api import sync_playwright
    from test_native_runtime import BOARDS, homarr_login, native_read, widget_url
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=[
            "--no-proxy-server", "--host-resolver-rules=MAP *.homeserver.test 127.0.0.1"])
        ctx = browser.new_context(ignore_https_errors=True)
        homarr_login(ctx.new_page(), "pilot-admin", BOARDS["pilot-admin"])
        board = native_read(ctx, BOARDS["pilot-admin"], True)
        assert board["isPublic"] is False
        assert len(board["items"]) == 1
        item = board["items"][0]
        assert item["id"] == BOARDS["pilot-admin"] + "-widget" and item["kind"] == "iframe"
        assert item["options"]["embedUrl"] == widget_url(BOARDS["pilot-admin"])
        assert sorted((place["width"], place["height"]) for place in item["layouts"]) == [(3, 10), (12, 6)]
        browser.close()
    print("PASS: private catalog and native re-login survived container recreation")
else:
    data = json.loads(Path(sys.argv[1]).read_text())[0]
    h = data["HostConfig"]
    assert data["Config"]["User"] == "10001:10001"
    assert h["ReadonlyRootfs"] and h["CapDrop"] == ["ALL"]
    assert not h["Privileged"] and not h.get("CapAdd")
    assert h["NetworkMode"] == "homarr-hardened-ci"
    assert h.get("PidMode") != "host" and h.get("IpcMode") != "host"
    assert any("no-new-privileges" in s for s in h["SecurityOpt"])
    assert {m["Destination"] for m in data["Mounts"] if m["RW"]} <= {
        "/appdata", "/tmp", "/run/nginx", "/app/apps/nextjs/.next/cache"}
    assert "/appdata" in {m["Destination"] for m in data["Mounts"] if m["RW"]}
    assert set(h["Tmpfs"]) == {"/tmp", "/run/nginx", "/app/apps/nextjs/.next/cache"}
    assert all("docker.sock" not in str(m) for m in data["Mounts"])
    print("PASS: UID/capability/rootfs/network/mount restrictions in Docker inspection")
