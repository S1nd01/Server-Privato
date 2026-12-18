"""Default-off embedding of the real controls frontend; no API privileges are granted here."""
from html import escape
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from starlette.responses import HTMLResponse, PlainTextResponse, Response
from starlette.routing import Route, Router

ASSET_DIR = Path(__file__).with_name("homarr_assets")
_ASSETS = {
    "widget.css": "text/css",
    "runtime.js": "application/javascript",
    "management.js": "application/javascript",
    "metrics.js": "application/javascript",
}
_DNS = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _origin(value):
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return None
    if (parsed.scheme != "https" or not hostname or not _DNS.fullmatch(hostname)
            or port == 0 or parsed.path or parsed.query or parsed.fragment):
        return None
    canonical = hostname if port in (None, 443) else f"{hostname}:{port}"
    return canonical if value == f"https://{canonical}" else None


async def resource(request):
    homarr = _origin(os.environ.get("HOMARR_CONTROLS_ORIGIN", ""))
    controls = _origin(os.environ.get("HOMARR_CONTROLS_WIDGET_ORIGIN", ""))
    if not homarr or not controls or homarr == controls or request.headers.get("host") != controls:
        return Response(status_code=404)
    asset = request.path_params.get("asset")
    if asset and asset not in _ASSETS:
        return Response(status_code=404)
    headers = {
        "Cache-Control": "private, no-store",
        "Content-Security-Policy": (
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            f"connect-src 'self' https://{homarr}; "
            f"form-action 'self'; base-uri 'none'; frame-ancestors https://{homarr}"
        ),
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }
    if asset:
        return PlainTextResponse((ASSET_DIR / asset).read_text(encoding="utf-8"),
                                 media_type=_ASSETS[asset], headers=headers)
    html = (ASSET_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace("__HOMARR_ORIGIN__", escape("https://" + homarr, quote=True)), headers=headers)


# An isolated static-only mount, so the existing dependency of every /api handler is unchanged.
controls_app = Router(routes=[
    Route("/", resource, methods=["GET"]),
    Route("/{asset}", resource, methods=["GET"]),
], redirect_slashes=False)
