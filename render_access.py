"""NIV access control v1: deny by default; shared viewer and administrator."""
import base64
import binascii
import hashlib
import hmac
import html
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

import idr109_payload
import styrke_payload
import teaching_dashboard

ROOT = Path(__file__).resolve().parent
SECTIONS = {
    "muskelfysiologi-forklart": "Muskelfysiologi forklart",
    "modellperson": "Modellperson",
    "styrke-identifiserbarhet": "Styrkeidentifiserbarhet",
    "bobbert-hopp-og-kneboy": "Bobbert: hopp og knebøy",
    "jumpsim": "JumpSim",
    "fra-hopp-til-loping": "Fra hopp til løping – oversikt",
    "fra-hopp-til-loping/dorn": "↳ Dorn",
    "fra-hopp-til-loping/fjaerbein": "↳ Fjærbein",
    "fra-hopp-til-loping/helmann-s1": "↳ Helmann S1",
    "fra-hopp-til-loping/hoppestokken": "↳ Hoppestokken",
    "fra-hopp-til-loping/kraftbudsjett": "↳ Kraftbudsjett",
    "fra-hopp-til-loping/muskelkrav": "↳ Muskelkrav",
    "fra-hopp-til-loping/tomasse-m2b": "↳ Tomasse M2b",
    "fra-hopp-til-loping/tomasse-m2c": "↳ Tomasse M2c",
    "hoppemodell-loping": "Hoppemodell løping",
    "hoppemodell-loping-test": "Hoppemodell løping – test",
    "hoppemodell-vevsbelastning": "Vevsbelastning",
    "utholdenhet": "Utholdenhet",
    "styrke-forklart": "Styrke forklart – Fra myosin til styrkeprestasjon",
    "idr109": "IDR109 – læringslandskap (studentversjon)",
}
# Sections served from one private file outside the checkout, never from a directory mount.
FILE_SECTIONS = {"idr109", "styrke-forklart"}
LEVELS = {"public": "Offentlig", "viewer": "Felles brukertilgang", "admin": "Kun administrator"}
STATUSES = {"unclassified": "Ikke klassifisert", "development": "Under utvikling",
            "review": "Faglig kontroll", "beta": "Testversjon", "published": "Ferdigstilt"}

def credentials(prefix, default_user="", optional=False):
    user = os.getenv(prefix + "_USERNAME", default_user)
    password = os.getenv(prefix + "_PASSWORD", "")
    if optional and not user and not password:
        return None
    if not user or ":" in user or len(password) < 16:
        raise RuntimeError("Invalid credentials for " + prefix + "; minimum password length is 16.")
    return (user + ":" + password).encode("utf-8")

ADMIN = credentials("NIV", "niv")
VIEWER = credentials("NIV_VIEW", optional=True)
if VIEWER and (VIEWER.split(b":", 1)[0] == ADMIN.split(b":", 1)[0]
               or VIEWER.split(b":", 1)[1] == ADMIN.split(b":", 1)[1]):
    raise RuntimeError("Viewer username and password must differ from administrator credentials.")
CSRF = hmac.new(ADMIN, b"niv-admin-policy-v1", hashlib.sha256).hexdigest()

def default_policy():
    return {"closed": True, "sections": {s: {"access": "admin", "status": "unclassified"}
                                        for s in SECTIONS}}

def upgrade(policy):
    """Add sections introduced after the policy was stored, closed by default (admin, unclassified)."""
    if isinstance(policy, dict) and isinstance(policy.get("sections"), dict):
        for s in SECTIONS:
            policy["sections"].setdefault(s, {"access": "admin", "status": "unclassified"})
    return policy

def validate(policy):
    if (not isinstance(policy, dict) or set(policy) != {"closed", "sections"}
            or type(policy["closed"]) is not bool or not isinstance(policy["sections"], dict)
            or set(policy["sections"]) != set(SECTIONS)):
        raise ValueError("Invalid policy")
    for p in policy["sections"].values():
        if (not isinstance(p, dict) or set(p) != {"access", "status"}
                or p["access"] not in LEVELS or p["status"] not in STATUSES):
            raise ValueError("Invalid section policy")
    return policy

class Store:
    def __init__(self, dsn="", path=""):
        if dsn and path:
            raise RuntimeError("Configure only one database backend.")
        self.dsn, self.path = dsn, path
        self.ready = False
        self.lock = threading.Lock()

    @property
    def configured(self):
        return bool(self.dsn or self.path)

    @contextmanager
    def connection(self):
        if self.dsn:
            import psycopg
            db = psycopg.connect(self.dsn, connect_timeout=5)
        elif self.path:
            db = sqlite3.connect(self.path, timeout=5)
        else:
            raise RuntimeError("No durable database configured")
        try:
            with db:
                if self.dsn:
                    db.execute("SET LOCAL statement_timeout = 5000")
                yield db
        finally:
            db.close()

    def execute(self, db, query, params=()):
        if self.dsn:
            query = query.replace("?", "%s")
        return db.execute(query, params)

    def initialize(self):
        with self.lock:
            if self.ready:
                return
            with self.connection() as db:
                self.execute(db, "CREATE TABLE IF NOT EXISTS niv_policy (id INTEGER PRIMARY KEY, rev INTEGER NOT NULL, payload TEXT NOT NULL)")
                self.execute(db, "INSERT INTO niv_policy (id, rev, payload) VALUES (1, 1, ?) ON CONFLICT (id) DO NOTHING",
                             (json.dumps(default_policy()),))
            self.ready = True

    def read(self):
        self.initialize()
        with self.connection() as db:
            row = self.execute(db, "SELECT rev, payload FROM niv_policy WHERE id=1").fetchone()
        if not row:
            raise RuntimeError("Missing policy")
        return int(row[0]), validate(upgrade(json.loads(row[1])))

    def save(self, revision, policy):
        validate(policy)
        self.initialize()
        with self.connection() as db:
            cur = self.execute(db, "UPDATE niv_policy SET rev=rev+1, payload=? WHERE id=1 AND rev=?",
                               (json.dumps(policy), revision))
            return cur.rowcount == 1

STORE = Store(os.getenv("NIV_DATABASE_URL", ""), os.getenv("NIV_SQLITE_PATH", ""))

async def current_policy():
    if not STORE.configured:
        return None, default_policy(), "Ingen varig database konfigurert. Alle ressurser er stengt for andre enn administrator."
    try:
        revision, policy = await run_in_threadpool(STORE.read)
        return revision, policy, ""
    except Exception:
        # Do not disclose connection strings, database errors or credentials to clients.
        return None, default_policy(), "Databasen er utilgjengelig eller inneholder ugyldige regler. Sikker standard er aktiv."

def role(headers):
    auth = dict(headers).get(b"authorization", b"")
    scheme, _, token = auth.partition(b" ")
    if scheme.lower() != b"basic":
        return "anonymous"
    try:
        value = base64.b64decode(token, validate=True)
    except (ValueError, binascii.Error):
        return "anonymous"
    if hmac.compare_digest(value, ADMIN):
        return "admin"
    if VIEWER is not None and hmac.compare_digest(value, VIEWER):
        return "viewer"
    return "anonymous"

def denied(who):
    if who == "viewer":
        return PlainTextResponse("Du har ikke tilgang til denne ressursen.", status_code=403)
    return PlainTextResponse("Innlogging kreves.", status_code=401,
        headers={"WWW-Authenticate": 'Basic realm="Norsk idrettsvitenskap", charset="UTF-8"'})

def permitted(policy, who, section):
    if who == "admin":
        return True
    if policy["closed"]:
        return False
    if section is None:  # public landing page
        return True
    access = policy["sections"][section]["access"]
    return access == "public" or (access == "viewer" and who == "viewer")

styrke_payload.provision(root=ROOT)
idr109_payload.provision(root=ROOT)  # private payload (pinned commit + SHA-256); failure leaves IDR109 at 404
_VERIFIED = {}

def _sha256_ok(path):
    """If NIV_IDR109_SHA256 is set, serve only a file with exactly that hash (cached per file version)."""
    expected = os.getenv("NIV_IDR109_SHA256", "").strip().lower()
    if not expected:
        return True
    st = path.stat()
    key = (str(path), st.st_ino, st.st_size, st.st_mtime_ns)
    if key not in _VERIFIED:
        _VERIFIED.clear()
        _VERIFIED[key] = idr109_payload.sha256_file(path) == expected
    return _VERIFIED[key]

def idr109_student_file():
    """Exactly one configured student artifact, outside the public checkout; otherwise None (404)."""
    value = os.getenv("NIV_IDR109_FILE", "")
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
    """Exactly one hash-verified file outside the checkout."""
    expected = os.getenv("NIV_STYRKE_SHA256", "").strip().lower()
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        return None
    try:
        candidate = Path(os.getenv("NIV_STYRKE_FILE", ""))
        if not candidate.is_absolute() or candidate.name != "styrke-forklart.html":
            return None
        candidate = candidate.resolve(strict=True)
        if candidate.name != "styrke-forklart.html" or ROOT in candidate.parents or not candidate.is_file():
            return None
        return candidate if styrke_payload.sha256_file(candidate) == expected else None
    except (OSError, RuntimeError, ValueError):
        return None

STYRKE_ENTRY = """
      <article class="model" style="min-height:0;margin-bottom:16px">
        <span class="label">Felles interaktivt faggrunnlag</span>
        <h3>Styrke forklart</h3>
        <p><strong>Fra myosin til styrkeprestasjon</strong></p>
        <p>1. bachelor · 2. bachelor · Master</p>
        <div class="links"><a href="/styrke-forklart/">Åpne Styrke forklart</a></div>
      </article>"""

IDR109_ENTRY = """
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

async def home(request):
    index = ROOT / "index.html"
    who, policy = request.scope.get("niv.who"), request.scope.get("niv.policy")
    def visible(section):
        return who == "admin" or (policy is not None and not policy["closed"]
                                  and policy["sections"][section]["access"] != "admin")
    show_styrke = visible("styrke-forklart") and styrke_module_file() is not None
    show_idr = visible("idr109") and idr109_student_file() is not None
    if not show_styrke and not show_idr:
        return FileResponse(index, media_type="text/html")
    content = index.read_text(encoding="utf-8")
    if show_styrke:
        marker = '<h2 id="muskel-tittel">Muskelmekanikk og styrke</h2>'
        content = content.replace(marker, marker + STYRKE_ENTRY, 1)
    if show_idr:
        content = content.replace('<main class="wrap">', '<main class="wrap">' + IDR109_ENTRY, 1)
    return HTMLResponse(content)

async def styrke(request):
    module_file = styrke_module_file()
    if module_file is None:
        return PlainTextResponse("Not found", status_code=404)
    if request.url.path == "/styrke-forklart":
        return RedirectResponse("/styrke-forklart/", status_code=307)
    return FileResponse(module_file, media_type="text/html")

async def idr109(request):
    student_file = idr109_student_file()
    if student_file is None:
        return PlainTextResponse("Not found", status_code=404)
    if request.url.path == "/idr109":
        return RedirectResponse("/idr109/", status_code=307)
    return FileResponse(student_file, media_type="text/html")

async def health(request):
    return PlainTextResponse("ok")

def options(mapping, current):
    return "".join(f'<option value="{k}"{" selected" if k == current else ""}>{html.escape(v)}</option>'
                   for k, v in mapping.items())

async def admin_page(request):
    revision, policy, error = await current_policy()
    disabled = " disabled" if revision is None else ""
    rows = "".join(
        f'<tr><th scope="row"><a href="/{s}/">{html.escape(name)}</a><small>/{s}/</small></th>'
        f'<td><select name="access_{s}"{disabled}>{options(LEVELS, policy["sections"][s]["access"])}</select></td>'
        f'<td><select name="status_{s}"{disabled}>{options(STATUSES, policy["sections"][s]["status"])}</select></td></tr>'
        for s, name in SECTIONS.items())
    notice = (f'<p class="warn">{html.escape(error)}</p>' if error else
              '<p class="ok">Varig lagring aktiv. Endringer gjelder etter lagring.</p>')
    viewer_notice = ("Felles brukerkonto er konfigurert." if VIEWER else
                     "Felles brukerkonto er ikke konfigurert; slike ressurser er foreløpig kun tilgjengelige for administrator.")
    checked = " checked" if policy["closed"] else ""
    saved = '<p class="ok">Innstillingene er lagret.</p>' if request.query_params.get("saved") == "1" and not error else ""
    return HTMLResponse(f"""<!doctype html><html lang="nb"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>NIV – tilgangsstyring</title>
<style>body{{font:16px system-ui,sans-serif;color:#17312c;background:#f4f7f6;margin:0}}
header{{background:#14332e;color:white;padding:22px max(20px,calc((100vw - 1080px)/2))}}
main{{max-width:1080px;margin:30px auto;padding:0 18px}}h1{{margin:0;font-size:26px}}
section{{background:white;border:1px solid #ccd9d3;border-radius:12px;padding:22px;margin:18px 0}}
table{{width:100%;border-collapse:collapse}}th,td{{text-align:left;padding:14px 8px;border-bottom:1px solid #e1e8e4}}
small{{display:block;color:#566a62;font-weight:normal;margin-top:5px}}a{{color:#176450}}
select,button{{font:inherit;padding:10px;border:1px solid #aebdb6;border-radius:6px;max-width:100%}}
button{{background:#164c3f;color:white;cursor:pointer}}button:disabled{{opacity:.5;cursor:not-allowed}}
.warn{{background:#fff1d9;padding:12px;border-radius:6px}}.ok{{background:#e4f2e9;padding:12px;border-radius:6px}}
.scroll{{overflow-x:auto}}label{{font-weight:600}}input{{width:18px;height:18px;vertical-align:middle}}
</style></head><body><header><h1>Norsk idrettsvitenskap · administrasjon</h1></header><main>
<p><a href="/">Til forsiden</a> · <a href="/admin/undervisning">Undervisningsdashbord</a> · Tilgangsstyring v1</p>{notice}{saved}
<form method="post" action="/admin">
<input type="hidden" name="csrf" value="{CSRF}"><input type="hidden" name="rev" value="{revision}">
<section><h2>Global stenging</h2>
<label><input type="checkbox" name="closed" value="1"{checked}{disabled}> Steng hele nettstedet for andre enn administrator</label>
<p>Individuelle regler beholdes når nettstedet er stengt. Å åpne nettstedet gjør forsiden offentlig, men endrer ikke tilgangsreglene for modellene.</p>
</section><section><h2>Ressurser</h2><p>{viewer_notice}</p>
<p>Tilgang og publiseringsstatus er uavhengige. Status er kun redaksjonell informasjon. Undermodellene har egne regler som går foran oversiktssidens regel.</p>
<div class="scroll"><table><thead><tr><th>Ressurs</th><th>Tilgang</th><th>Publiseringsstatus</th></tr></thead>
<tbody>{rows}</tbody></table></div><p><button type="submit"{disabled}>Lagre alle innstillinger</button></p>
<p>Revisjon: {revision if revision is not None else "–"}</p></section></form>
<p>Beskyttelsen gjelder Render. Offentlige kopier i GitHub eller andre tjenester må stenges separat.
Forsiden viser modellnavn også når modellene er beskyttet. Felles brukertilgang er ikke personlige kontoer.</p>
</main></body></html>""")

async def admin_save(request):
    if not STORE.configured:
        return PlainTextResponse("Ingen varig database konfigurert.", status_code=503)
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/x-www-form-urlencoded":
        return PlainTextResponse("Ugyldig skjemaformat.", status_code=415)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 32768:
            return PlainTextResponse("Skjema for stort.", status_code=413)
    try:
        fields = parse_qs(body.decode("utf-8"), strict_parsing=True, max_num_fields=3 + 2 * len(SECTIONS))
        def one(key):
            values = fields[key]
            if len(values) != 1:
                raise ValueError("Duplicate field")
            return values[0]
        if not hmac.compare_digest(one("csrf").encode("utf-8"), CSRF.encode("ascii")):
            return PlainTextResponse("Ugyldig sikkerhetstoken.", status_code=403)
        expected = {"csrf", "rev"} | {f"{prefix}_{s}" for s in SECTIONS for prefix in ("access", "status")}
        if set(fields) - {"closed"} != expected or ("closed" in fields and one("closed") != "1"):
            raise ValueError("Unexpected fields")
        revision = int(one("rev"))
        policy = validate({"closed": "closed" in fields, "sections": {
            s: {"access": one("access_" + s), "status": one("status_" + s)} for s in SECTIONS}})
    except (ValueError, KeyError, TypeError):
        return PlainTextResponse("Ugyldige eller ufullstendige regler.", status_code=400)
    try:
        saved = await run_in_threadpool(STORE.save, revision, policy)
    except Exception:
        return PlainTextResponse("Kunne ikke lagre. Ingen endring bekreftet.", status_code=503)
    if not saved:
        return PlainTextResponse("Innstillingene er endret i en annen økt. Åpne /admin på nytt.", status_code=409)
    return RedirectResponse("/admin?saved=1", status_code=303)

async def teaching_page(request):
    return await teaching_dashboard.page(request, STORE, CSRF)

async def teaching_save(request):
    return await teaching_dashboard.save(request, STORE, CSRF)

async def teaching_upload(request):
    return await teaching_dashboard.upload(request, STORE, CSRF)

async def teaching_presentation(request):
    return await teaching_dashboard.presentation(request, STORE)

site = Starlette(routes=[
    Route("/healthz", health),
    Route("/", home),
    Route("/index.html", home),
    Route("/admin", admin_page, methods=["GET"]),
    Route("/admin", admin_save, methods=["POST"]),
    Route(teaching_dashboard.PATH, teaching_page, methods=["GET"]),
    Route(teaching_dashboard.PATH, teaching_save, methods=["POST"]),
    Route(teaching_dashboard.BANK, teaching_presentation, methods=["GET"]),
    Route(teaching_dashboard.BANK, teaching_upload, methods=["POST"]),
    Route("/styrke-forklart", styrke),
    Route("/styrke-forklart/", styrke),
    Route("/idr109", idr109),
    Route("/idr109/", idr109),
    *[Mount("/" + name, app=StaticFiles(directory=ROOT / name, html=True))
      for name in SECTIONS if "/" not in name and name not in FILE_SECTIONS],
])

async def app(scope, receive, send):
    if scope["type"] != "http":
        await site(scope, receive, send)
        return
    async def guarded_send(message):
        if message["type"] == "http.response.start":
            replacements = {
                b"cache-control": b"private, no-store",
                b"x-robots-tag": b"noindex, nofollow",
                b"x-content-type-options": b"nosniff",
                b"x-frame-options": b"SAMEORIGIN",
                b"referrer-policy": b"same-origin",
            }
            headers = [(k, v) for k, v in message.get("headers", []) if k.lower() not in replacements]
            headers.extend(replacements.items())
            message = {**message, "headers": headers}
        await send(message)
    async def reply(response):
        await response(scope, receive, guarded_send)
    path = scope.get("path", "")
    if (chr(92) in path or "%" in path or "//" in path or
            any(part.startswith(".") for part in path.split("/") if part)):
        await reply(PlainTextResponse("Not found", status_code=404))
        return
    if path == "/healthz" and scope["method"] in ("GET", "HEAD"):
        await reply(PlainTextResponse("ok"))
        return
    who = role(scope.get("headers", []))
    scope["niv.who"] = who
    if path == "/admin" or path.startswith("/admin/"):
        if who != "admin":
            await reply(denied(who))
            return
    elif path in ("/", "/index.html") or any(path == "/" + s or path.startswith("/" + s + "/") for s in SECTIONS):
        section = None if path in ("/", "/index.html") else max(
            (s for s in SECTIONS if path == "/" + s or path.startswith("/" + s + "/")), key=len)
        if who != "admin":
            _, policy, _ = await current_policy()
            scope["niv.policy"] = policy
            if not permitted(policy, who, section):
                await reply(denied(who))
                return
    else:
        await reply(PlainTextResponse("Not found", status_code=404))
        return
    await site(scope, receive, guarded_send)
