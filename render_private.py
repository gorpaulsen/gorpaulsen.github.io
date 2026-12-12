"""Temporary password gate for the entire NIV static website."""
import os
import base64
import binascii
import hmac
from pathlib import Path
from starlette.applications import Starlette
from starlette.responses import FileResponse, PlainTextResponse
from starlette.routing import Route, Mount
from starlette.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
USERNAME = os.environ.get("NIV_USERNAME", "niv")
PASSWORD = os.environ.get("NIV_PASSWORD", "")
if not USERNAME or ":" in USERNAME or len(PASSWORD) < 16:
    raise RuntimeError("Set NIV_PASSWORD to at least 16 characters; NIV_USERNAME defaults to niv.")
EXPECTED = (USERNAME + ":" + PASSWORD).encode("utf-8")
SECTIONS = (
    "bobbert-hopp-og-kneboy", "fra-hopp-til-loping",
    "hoppemodell-loping-test", "hoppemodell-loping",
    "hoppemodell-vevsbelastning", "jumpsim", "modellperson",
    "muskelfysiologi-forklart", "styrke-identifiserbarhet", "utholdenhet",
)

async def home(request):
    return FileResponse(ROOT / "index.html", media_type="text/html")

async def health(request):
    return PlainTextResponse("ok")

site = Starlette(routes=[
    Route("/healthz", health),
    Route("/", home),
    Route("/index.html", home),
    *[Mount("/" + name, app=StaticFiles(directory=ROOT / name, html=True))
      for name in SECTIONS],
])

async def app(scope, receive, send):
    if scope["type"] != "http":
        await site(scope, receive, send)
        return
    async def protected_send(message):
        if message["type"] == "http.response.start":
            headers = [(k, v) for k, v in message.get("headers", [])
                       if k.lower() not in (b"cache-control", b"x-robots-tag")]
            headers.extend([(b"cache-control", b"private, no-store"),
                            (b"x-robots-tag", b"noindex, nofollow"),
                            (b"x-content-type-options", b"nosniff")])
            message = {**message, "headers": headers}
        await send(message)
    path = scope.get("path", "")
    if path == "/healthz":
        await site(scope, receive, protected_send)
        return
    auth = dict(scope.get("headers", [])).get(b"authorization", b"")
    scheme, _, token = auth.partition(b" ")
    valid = False
    if scheme.lower() == b"basic":
        try:
            valid = hmac.compare_digest(base64.b64decode(token, validate=True), EXPECTED)
        except (ValueError, binascii.Error):
            pass
    if not valid:
        response = PlainTextResponse("Norsk idrettsvitenskap - midlertidig lukket.",
            status_code=401, headers={"WWW-Authenticate": 'Basic realm="Norsk idrettsvitenskap", charset="UTF-8"'})
        await response(scope, receive, protected_send)
        return
    if any(part.startswith(".") for part in path.split("/") if part):
        await PlainTextResponse("Not found", status_code=404)(scope, receive, protected_send)
        return
    await site(scope, receive, protected_send)
