"""Temporary password gate for the entire NIV static website."""
import os
import base64
import binascii
import hmac
from pathlib import Path
from starlette.applications import Starlette
from starlette.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route, Mount
from starlette.staticfiles import StaticFiles
import idr109_payload
import styrke_payload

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

styrke_payload.provision(root=ROOT)
idr109_payload.provision(root=ROOT)  # private payload (pinned commit + SHA-256); failure leaves IDR109 at 404
_VERIFIED = {}


def _sha256_ok(path):
    """If NIV_IDR109_SHA256 is set, serve only a file with exactly that hash (cached per file version)."""
    expected = os.environ.get("NIV_IDR109_SHA256", "").strip().lower()
    if not expected:
        return True
    st = path.stat()
    key = (str(path), st.st_ino, st.st_size, st.st_mtime_ns)
    if key not in _VERIFIED:
        _VERIFIED.clear()
        _VERIFIED[key] = idr109_payload.sha256_file(path) == expected
    return _VERIFIED[key]


def idr109_student_file():
    """Serve exactly one configured student artifact, outside the public checkout."""
    value = os.environ.get("NIV_IDR109_FILE", "")
    if not value:
        return None
    try:
        candidate = Path(value)
        if not candidate.is_absolute() or candidate.name != "idr109-student.html":
            return None
        candidate = candidate.resolve(strict=True)
        if candidate.name != "idr109-student.html" or ROOT in candidate.parents:
            return None
        return candidate if candidate.is_file() and _sha256_ok(candidate) else None
    except (OSError, RuntimeError, ValueError):
        return None


def styrke_module_file():
    """Serve one pinned, hash-verified module outside the public checkout."""
    expected = os.environ.get("NIV_STYRKE_SHA256", "").strip().lower()
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        return None
    try:
        candidate = Path(os.environ.get("NIV_STYRKE_FILE", ""))
        if not candidate.is_absolute() or candidate.name != "styrke-forklart.html":
            return None
        candidate = candidate.resolve(strict=True)
        if candidate.name != "styrke-forklart.html" or ROOT in candidate.parents or not candidate.is_file():
            return None
        return candidate if styrke_payload.sha256_file(candidate) == expected else None
    except (OSError, RuntimeError, ValueError):
        return None


async def styrke(request):
    module_file = styrke_module_file()
    if module_file is None:
        return PlainTextResponse("Not found", status_code=404)
    if request.url.path == "/styrke-forklart":
        return RedirectResponse("/styrke-forklart/", status_code=307)
    return FileResponse(module_file, media_type="text/html")


async def home(request):
    index = ROOT / "index.html"
    has_idr109 = idr109_student_file() is not None
    has_styrke = styrke_module_file() is not None
    if not has_idr109 and not has_styrke:
        return FileResponse(index, media_type="text/html")
    content = index.read_text(encoding="utf-8")
    if has_styrke:
        marker = '<h2 id="muskel-tittel">Muskelmekanikk og styrke</h2>'
        featured = """
      <article class="model" style="min-height:0;margin-bottom:16px">
        <span class="label">Felles interaktivt faggrunnlag</span>
        <h3>Styrke forklart</h3>
        <p><strong>Fra myosin til styrkeprestasjon</strong></p>
        <p>Fra molekylære mekanismer og muskelfunksjon til kraft, leddmoment og styrkeprestasjon. 1. bachelor, 2. bachelor og master.</p>
        <div class="links"><a href="/styrke-forklart/">Åpne Styrke forklart</a></div>
      </article>"""
        content = content.replace(marker, marker + featured, 1)
    if not has_idr109:
        return HTMLResponse(content)
    entry = """
    <section id="idr109" aria-labelledby="idr109-title">
      <h2 id="idr109-title">Undervisning</h2>
      <div class="grid"><article class="model">
        <span class="label">Bachelor · IDR109</span>
        <h3>IDR109 – læringslandskap</h3>
        <p>Fagkort, modeller og kritisk lesing av pensumlitteratur.</p>
        <div class="links"><a href="/idr109/">Åpne IDR109</a>
          <a href="/idr109/#feilleiting">Feilleiting</a></div>
      </article></div>
    </section>"""
    content = content.replace('<main class="wrap">', '<main class="wrap">' + entry, 1)
    return HTMLResponse(content)


async def idr109(request):
    student_file = idr109_student_file()
    if student_file is None:
        return PlainTextResponse("Not found", status_code=404)
    if request.url.path == "/idr109":
        return RedirectResponse("/idr109/", status_code=307)
    return FileResponse(student_file, media_type="text/html")

async def health(request):
    return PlainTextResponse("ok")

site = Starlette(routes=[
    Route("/healthz", health),
    Route("/", home),
    Route("/index.html", home),
    Route("/styrke-forklart", styrke),
    Route("/styrke-forklart/", styrke),
    Route("/idr109", idr109),
    Route("/idr109/", idr109),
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
