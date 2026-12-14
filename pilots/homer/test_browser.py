from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from prepare import prepare

with TemporaryDirectory() as temp:
    root = Path(temp)
    original = "<title>Pannello originale</title><p>Fixture Pannello</p>"
    (root / "index.html").write_text(original)
    prepare(root)
    assert (root / "index.html").read_text() == original
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=root))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        with sync_playwright() as playwright, playwright.chromium.launch() as browser:
            page = browser.new_page()
            urls = []
            page.on("request", lambda req: urls.append(req.url))
            page.goto(base + "/homer-preview/")
            link = page.get_by_role("link", name="Apri il Pannello", exact=False)
            expect(link).to_be_visible()
            assert not any(url.startswith(base + "/api/") for url in urls)
            assert all(url.startswith(base + "/homer-preview/") for url in urls), urls
            scopes = page.evaluate("async () => (await navigator.serviceWorker.getRegistrations()).map(r => r.scope)")
            assert all(scope == base + "/homer-preview/" for scope in scopes)
            link.click()
            expect(page).to_have_title("Pannello originale")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
