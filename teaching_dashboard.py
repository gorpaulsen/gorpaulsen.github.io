"""Administrator-only teaching dashboard. No Drive IDs or teaching content in public Git."""
import base64
import gzip
import hashlib
import hmac
import html
import json
import os
import re
from urllib.parse import parse_qs, urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

PATH = "/admin/undervisning"
BANK = PATH + "/presentasjon"
MAX_BANK = 14 * 1024 * 1024
RESOURCE_NAMES = {
    "web": ("Webfil i Drive", "Åpne webfil i Drive"),
    "ppt": ("PowerPoint", "Åpne PowerPoint"),
    "pdf": ("PDF", "Åpne PDF"),
    "plan": ("Kjøreplan", "Åpne kjøreplan"),
    "activities": ("Studentaktiviteter", "Åpne aktiviteter"),
    "answers": ("Svarforslag (kun underviser)", "Åpne svarforslag"),
    "board1": ("Tavleark – muskelfunksjon", "Åpne tavleark"),
    "board2": ("Tavleark – styrketrening", "Åpne tavleark"),
    "board3": ("Tavleark – spenst og hurtighet", "Åpne tavleark"),
    "board4": ("Tavleark – koordinasjon", "Åpne tavleark"),
    "quiz": ("Quiz 0 – importfil", "Åpne quizfil i Drive"),
    "quizmaster": ("QuizMaster", "Åpne QuizMaster"),
    "drive": ("IDR109 – mappe", "Åpne Drive"),
}
SESSIONS = [
    ("Samling 1", "Muskelen", "Fra nervesignal til kraft · lengde, hastighet og momentarm"),
    ("Samling 2", "Styrke og spenst", "Styrketrening · hva gir et høyt hopp?"),
    ("Samling 3", "Hurtighet, teknikk og læring", "Akselerasjon og toppfart · koordinasjon, teknikk og læring"),
]

def esc(s):
    return html.escape(str(s), quote=True)

def safe_url(value):
    if not isinstance(value, str) or len(value) > 1500 or any(ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
        raise ValueError("Invalid link")
    if not value:
        return ""
    p = urlsplit(value)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (None, 443):
        raise ValueError("Only HTTPS links are permitted")
    return value

def clean(raw):
    if not isinstance(raw, dict) or set(raw) != {"resources", "done"}:
        raise ValueError("Invalid dashboard")
    if not isinstance(raw["resources"], dict) or set(raw["resources"]) != set(RESOURCE_NAMES):
        raise ValueError("Invalid resources")
    if not isinstance(raw["done"], list) or len(raw["done"]) != 3 or any(type(v) is not bool for v in raw["done"]):
        raise ValueError("Invalid sessions")
    resources = {}
    for key, entry in raw["resources"].items():
        if not isinstance(entry, dict) or set(entry) != {"url", "version"}:
            raise ValueError("Invalid resource")
        version = entry["version"]
        if not isinstance(version, str) or len(version) > 100 or any(ord(c) < 32 for c in version):
            raise ValueError("Invalid version")
        resources[key] = {"url": safe_url(entry["url"]), "version": version.strip()}
    return {"resources": resources, "done": raw["done"]}

def base_defaults():
    result = {"resources": {k: {"url": "", "version": ""} for k in RESOURCE_NAMES}, "done": [False]*3}
    result["resources"]["quizmaster"] = {"url": "https://quizmaster-live-5pyc.onrender.com/host", "version": "Quizleder"}
    return result

def defaults():
    result = base_defaults()
    try:
        raw = json.loads(os.getenv("NIV_TEACH_DASHBOARD_DEFAULTS", "{}"))
        if isinstance(raw, dict):
            for k in RESOURCE_NAMES:
                if k in raw:
                    result["resources"][k] = raw[k]
        return clean(result)
    except (ValueError, TypeError):
        return {"resources": {k: {"url": "", "version": ""} for k in RESOURCE_NAMES}, "done": [False]*3}

def dashboard_read(store):
    initial = defaults()
    with store.connection() as db:
        store.execute(db, "CREATE TABLE IF NOT EXISTS niv_teaching_dashboard (id INTEGER PRIMARY KEY, rev INTEGER NOT NULL, payload TEXT NOT NULL)")
        store.execute(db, "INSERT INTO niv_teaching_dashboard (id,rev,payload) VALUES (1,1,?) ON CONFLICT (id) DO NOTHING", (json.dumps(initial),))
        row = store.execute(db, "SELECT rev,payload FROM niv_teaching_dashboard WHERE id=1").fetchone()
        # A visit before the private configuration was supplied can create an
        # untouched empty row. Initialize only that exact row, never user edits.
        if int(row[0]) == 1 and clean(json.loads(row[1])) == base_defaults() and initial != base_defaults():
            store.execute(db, "UPDATE niv_teaching_dashboard SET rev=rev+1,payload=? WHERE id=1 AND rev=1 AND payload=?",
                          (json.dumps(initial), row[1]))
            row = store.execute(db, "SELECT rev,payload FROM niv_teaching_dashboard WHERE id=1").fetchone()
    return int(row[0]), clean(json.loads(row[1]))

def dashboard_save(store, revision, data):
    with store.connection() as db:
        return store.execute(db, "UPDATE niv_teaching_dashboard SET rev=rev+1,payload=? WHERE id=1 AND rev=?",
                             (json.dumps(clean(data)),revision)).rowcount == 1

def bank_table(store, db):
    store.execute(db, "CREATE TABLE IF NOT EXISTS niv_teaching_bank (id INTEGER PRIMARY KEY, filename TEXT NOT NULL, digest TEXT NOT NULL, payload TEXT NOT NULL)")

def bank_info(store):
    with store.connection() as db:
        bank_table(store, db)
        row = store.execute(db, "SELECT filename,digest FROM niv_teaching_bank WHERE id=1").fetchone()
    return row

def bank_save(store, name, data):
    digest = hashlib.sha256(data).hexdigest()
    payload = base64.b64encode(gzip.compress(data, compresslevel=5)).decode("ascii")
    with store.connection() as db:
        bank_table(store, db)
        store.execute(db, "INSERT INTO niv_teaching_bank (id,filename,digest,payload) VALUES (1,?,?,?) ON CONFLICT (id) DO UPDATE SET filename=excluded.filename,digest=excluded.digest,payload=excluded.payload", (name,digest,payload))

def bank_read(store):
    with store.connection() as db:
        bank_table(store, db)
        row = store.execute(db, "SELECT filename,digest,payload FROM niv_teaching_bank WHERE id=1").fetchone()
    if not row:
        return None
    data = gzip.decompress(base64.b64decode(row[2], validate=True))
    if len(data) > MAX_BANK or hashlib.sha256(data).hexdigest() != row[1]:
        raise ValueError("Bank integrity failure")
    return data

def button(resources, key, primary=False, title=None):
    resource = resources[key]
    title = title or RESOURCE_NAMES[key][1]
    if not resource["url"]:
        return '<span class="btn disabled">Lenke mangler</span>'
    return f'<a class="btn{" primary" if primary else ""}" href="{esc(resource["url"])}" target="_blank" rel="noopener noreferrer">{esc(title)}</a>'

def version(resources, key):
    return esc(resources[key]["version"] or "Versjon ikke angitt")

def resource_card(resources, key):
    return f'<article class="resource"><div><h3>{esc(RESOURCE_NAMES[key][0])}</h3><span class="version">{version(resources,key)}</span></div>{button(resources,key)}</article>'

STYLE = """
:root{color-scheme:light;--ink:#18332d;--muted:#52665f;--line:#d7e1dc;--green:#176450;--dark:#14332e}
*{box-sizing:border-box}body{margin:0;background:#f4f7f6;color:var(--ink);font:16px/1.5 system-ui,-apple-system,sans-serif}header{background:var(--dark);color:#fff;padding:18px 24px}header .wrap{display:flex;align-items:center;justify-content:space-between;gap:16px}.wrap{max-width:1120px;margin:auto}header a{color:white;text-decoration:none}header nav{display:flex;gap:18px;flex-wrap:wrap;font-size:14px}header strong{font-size:17px}main{padding:32px 24px 60px}h1,h2,h3,p{margin:0}h1{font-size:clamp(29px,4vw,39px);letter-spacing:-.035em;line-height:1.15}h2{font-size:22px;margin-bottom:14px;letter-spacing:-.015em}h3{font-size:17px;line-height:1.3}p{margin-top:8px;color:var(--muted)}.intro{display:flex;justify-content:space-between;align-items:end;gap:12px;margin-bottom:28px}.eyebrow{color:var(--green);font-size:14px;font-weight:700;margin-bottom:6px}.panel{border:1px solid var(--line);background:white;border-radius:14px;padding:22px;margin:0 0 20px}.launch{display:grid;grid-template-columns:1fr 1fr;gap:14px}.tile{background:#f6f9f7;border:1px solid var(--line);border-radius:10px;padding:18px;min-width:0}.tile h3{font-size:20px}.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:15px;align-items:center}.btn,button{display:inline-flex;align-items:center;justify-content:center;border:1px solid #bdcec5;border-radius:7px;background:white;color:var(--green);font:600 14px/1.3 system-ui,sans-serif;text-decoration:none;padding:11px 14px;cursor:pointer;text-align:center}.primary,button.primary{background:var(--green);border-color:var(--green);color:white}.btn:hover,button:hover{filter:brightness(.95)}a:focus-visible,button:focus-visible,summary:focus-visible,input:focus-visible{outline:3px solid #e3a244;outline-offset:3px}.disabled,button:disabled{opacity:.55;cursor:not-allowed}.version{display:inline-block;margin-top:3px;color:var(--muted);font-size:13px}.subtitle{font-size:14px;color:var(--muted)}.session-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}.session{border:1px solid var(--line);border-radius:9px;padding:16px}.session label{display:flex;align-items:center;gap:8px;font-weight:600;font-size:14px;margin-top:14px}input[type=checkbox]{width:18px;height:18px;accent-color:var(--green);flex-shrink:0}.resources{display:grid;grid-template-columns:1fr 1fr;gap:10px}.resource{display:flex;align-items:center;justify-content:space-between;gap:10px;border:1px solid var(--line);padding:13px;border-radius:9px}.resource h3{font-size:15px}.resource .btn{flex:0 0 auto}.status{font-size:14px;color:var(--muted)}.notice{padding:12px 14px;background:#fff3de;border:1px solid #e3ceac;border-radius:9px;margin-bottom:16px;color:#704c17}.ok{background:#e7f3eb;border-color:#c2dfcd;color:#1d6046}summary{cursor:pointer;font-weight:700;color:var(--green);font-size:16px}details .edit{margin-top:18px}.editrow{display:grid;grid-template-columns:180px 1fr 170px;gap:10px;align-items:center;margin-bottom:9px}.editrow label{font-weight:600;font-size:14px}.editrow input{width:100%;padding:10px;font:14px system-ui;border:1px solid #b8cac1;border-radius:6px;min-width:0}.foot{color:var(--muted);font-size:14px;margin-top:20px}#bank-file{max-width:100%;margin-top:12px}#upload-note{font-size:14px}.topline{display:flex;gap:10px;flex-wrap:wrap;align-items:center;justify-content:space-between;margin-bottom:12px}.topline h2{margin:0}.badge{background:#e6f0ec;color:var(--green);border-radius:99px;padding:4px 10px;font-size:13px;font-weight:650;white-space:nowrap}.footerlinks a{color:var(--green)}@media(max-width:760px){header .wrap,.intro{align-items:flex-start;flex-direction:column}.launch,.session-grid,.resources{grid-template-columns:1fr}.panel{padding:16px}main{padding:22px 14px}.editrow{grid-template-columns:1fr 1fr}.editrow label{grid-column:1/-1}.resource{align-items:flex-start;flex-wrap:wrap}}
"""

async def page(request, store, csrf):
    revision = None
    data = defaults()
    info = None
    notice = ""
    if store.configured:
        try:
            revision, data = await run_in_threadpool(dashboard_read, store)
            info = await run_in_threadpool(bank_info, store)
        except Exception:
            revision = None
            notice = "Varig lagring er utilgjengelig. Lenker fra grunnoppsettet vises; endringer kan ikke lagres nå."
    else:
        notice = "Varig lagring er ikke konfigurert. Lenker fra grunnoppsettet vises."
    if request.query_params.get("saved") == "1" and revision is not None:
        notice = "Endringene er lagret."
    if request.query_params.get("uploaded") == "1" and info:
        notice = "Webpresentasjonen er lagret."
    r = data["resources"]
    disabled = " disabled" if revision is None else ""
    saved = sum(data["done"])
    if not notice and not r["web"]["url"] and not info:
        notice = "Første gangs oppsett: legg inn dine egne Drive-lenker under Administrer lenker og versjoner. Last deretter opp godkjent HTML om ønskelig."
    notices = f'<div role="status" class="notice{" ok" if request.query_params.get("saved") == "1" or request.query_params.get("uploaded") == "1" else ""}">{esc(notice)}</div>' if notice else ""
    if info:
        launch = f'<a class="btn primary" href="{BANK}" target="_blank" rel="noopener">Start webpresentasjon</a>'
        bank_status = f'<p><strong>{esc(info[0])}</strong> · lagret i lukket undervisningsvisning.</p>'
    else:
        launch = button(r,"web",True,"Hent webfil")
        bank_status = '<p>Last opp den kontrollerte HTML-filen én gang for å starte den direkte her. Studentversjonen påvirkes ikke.</p>'
    sessions = "".join(f'<article class="session"><div class="eyebrow">{esc(s[0])}</div><h3>{esc(s[1])}</h3><p class="subtitle">{esc(s[2])}</p><label><input type="checkbox" name="done_{i}" value="1"{" checked" if data["done"][i] else ""}{disabled}> Gjennomført</label></article>' for i,s in enumerate(SESSIONS))
    edits = "".join(f'<div class="editrow"><label for="url_{k}">{esc(n[0])}</label><input type="url" id="url_{k}" name="url_{k}" aria-label="{esc(n[0])}, lenke" placeholder="https://…" value="{esc(r[k]["url"])}"{disabled}><input type="text" name="version_{k}" aria-label="{esc(n[0])}, versjon" placeholder="Versjon" maxlength="100" value="{esc(r[k]["version"])}"{disabled}></div>' for k,n in RESOURCE_NAMES.items())
    return HTMLResponse(f"""<!doctype html><html lang="nb"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>IDR109 – undervisning | Norsk idrettsvitenskap</title><style>{STYLE}</style></head><body>
<header><div class="wrap"><strong>Norsk idrettsvitenskap</strong><nav><a href="/">Forside</a><a href="/admin">Tilgangsstyring</a></nav></div></header>
<main class="wrap"><div class="intro"><div><div class="eyebrow">Undervisning · administrasjon</div><h1>IDR109 – Treningslære</h1><p>Våren 2027 · 3 × 2 × 45 minutter</p></div><span class="badge">Kun administrator</span></div>{notices}
<section class="panel"><h2>Start undervisningen</h2><div class="launch">
<article class="tile"><h3>Quiz 0 – forkunnskaper</h3><span class="version">{version(r,"quiz")}</span><p>Åpne importfilen i Drive, last den ned, åpne QuizMaster og velg filen i quizlederpanelet.</p><div class="actions">{button(r,"quizmaster",True)}{button(r,"quiz")}</div></article>
<article class="tile"><h3>Webpresentasjon</h3><span class="version">{version(r,"web")}</span>{bank_status}<div class="actions">{launch}{button(r,"pdf",title="PDF-reserve")}</div><details style="margin-top:14px"><summary>{"Bytt" if info else "Last opp"} webfil</summary><p class="subtitle">En selvstendig HTML-fil, maks 14 MB. Last opp kun undervisningsmateriell du har godkjent. Ikke del studenttilgang her.</p><input type="file" id="bank-file" accept=".html,text/html"{disabled}><div class="actions"><button type="button" id="upload" class="primary"{disabled}>Lagre webfil</button>{button(r,"web")}</div><p id="upload-note" role="status"></p></details></article>
</div></section>
<form method="post" action="{PATH}"><input type="hidden" name="csrf" value="{esc(csrf)}"><input type="hidden" name="rev" value="{revision if revision is not None else 0}">
<section class="panel"><div class="topline"><h2>Kjøreplan og samlinger</h2><span class="status">{saved} av 3 gjennomført</span></div><div class="session-grid">{sessions}</div><div class="actions">{button(r,"plan",True)}<button type="submit"{disabled}>Lagre framdrift</button><span class="version">{version(r,"plan")}</span></div></section>
<section class="panel"><h2>Undervisningsfiler</h2><div class="resources">{''.join(resource_card(r,k) for k in ("ppt","pdf","activities","answers","board1","board2","board3","board4"))}</div></section>
<section class="panel"><h2>Andre innganger</h2><div class="actions">{button(r,"drive")}<a class="btn" href="/idr109/" target="_blank" rel="noopener">Eksisterende studentportal</a><a class="btn" href="/muskelfysiologi-forklart/" target="_blank" rel="noopener">Muskelfysiologi forklart</a></div><p class="subtitle">Studentportalen er en egen publisert ressurs; den oppdateres ikke av dette dashbordet.</p></section>
<section class="panel"><details><summary>Administrer lenker og versjoner</summary><div class="edit"><p style="margin-bottom:18px">Endre lenke eller versjonsmerke når du har godkjent en ny fil. Lagring endrer ikke kildedokumentene i Drive.</p>{edits}<button class="primary" type="submit"{disabled}>Lagre lenker og versjoner</button></div></details></section></form>
<p class="foot">Dashbordet er kun tilgjengelig med NIVs eksisterende administratorinnlogging. Tilgangsregler for studentene administreres separat.</p>
</main><script>
const input=document.getElementById("bank-file"), btn=document.getElementById("upload"), note=document.getElementById("upload-note");
btn.addEventListener("click",async()=>{{
const file=input.files[0]; if(!file){{note.textContent="Velg en HTML-fil først.";return}}
if(file.size>{MAX_BANK}){{note.textContent="Filen er for stor.";return}}
if(!confirm("Lagre denne HTML-filen som aktiv undervisningspresentasjon?"))return;
btn.disabled=true;note.textContent="Lagrer …";
try{{const res=await fetch("{BANK}",{{method:"POST",headers:{{"Content-Type":"application/octet-stream","X-NIV-CSRF":"{esc(csrf)}","X-NIV-Filename":file.name}},body:file}});
if(!res.ok){{note.textContent="Lagring mislyktes ("+res.status+").";btn.disabled=false;return}}location.href="{PATH}?uploaded=1";
}}catch(e){{note.textContent="Lagring mislyktes. Prøv igjen.";btn.disabled=false;}}
}});
</script></body></html>""")

async def save(request, store, csrf):
    if not store.configured:
        return PlainTextResponse("Lagring er ikke konfigurert.", status_code=503)
    if request.headers.get("content-type","").split(";")[0] != "application/x-www-form-urlencoded":
        return PlainTextResponse("Ugyldig format.", status_code=415)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 45000:
            return PlainTextResponse("Skjema for stort.", status_code=413)
    try:
        fields = parse_qs(body.decode("utf-8"), keep_blank_values=True, strict_parsing=True, max_num_fields=2+2*len(RESOURCE_NAMES)+3)
        def one(k):
            if len(fields[k]) != 1:
                raise ValueError("Invalid field")
            return fields[k][0]
        if not hmac.compare_digest(one("csrf").encode(),csrf.encode()):
            return PlainTextResponse("Ugyldig sikkerhetstoken.", status_code=403)
        expected = {"csrf","rev"} | {prefix+k for k in RESOURCE_NAMES for prefix in ("url_","version_")}
        optional = {f"done_{i}" for i in range(3)}
        if set(fields)-optional != expected or any(one(k)!="1" for k in optional & set(fields)):
            raise ValueError("Unexpected fields")
        revision = int(one("rev"))
        data = clean({"resources": {k: {"url":one("url_"+k).strip(),"version":one("version_"+k)} for k in RESOURCE_NAMES}, "done": [f"done_{i}" in fields for i in range(3)]})
    except (ValueError, KeyError, TypeError, UnicodeError):
        return PlainTextResponse("Ugyldige felter. Bruk gyldige HTTPS-lenker.", status_code=400)
    try:
        ok = await run_in_threadpool(dashboard_save,store,revision,data)
    except Exception:
        return PlainTextResponse("Lagring mislyktes.",status_code=503)
    if not ok:
        return PlainTextResponse("Dashbordet er endret i en annen økt. Last siden på nytt.",status_code=409)
    return RedirectResponse(PATH+"?saved=1",status_code=303)

async def upload(request, store, csrf):
    if not store.configured:
        return PlainTextResponse("Lagring er ikke konfigurert.",status_code=503)
    if not hmac.compare_digest(request.headers.get("x-niv-csrf","").encode(),csrf.encode()):
        return PlainTextResponse("Ugyldig sikkerhetstoken.",status_code=403)
    if request.headers.get("content-type","").split(";")[0] != "application/octet-stream":
        return PlainTextResponse("Ugyldig filformat.",status_code=415)
    name=request.headers.get("x-niv-filename","")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}\.html",name,re.I):
        return PlainTextResponse("Ugyldig filnavn. Bruk .html.",status_code=400)
    body=bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body)>MAX_BANK:
            return PlainTextResponse("Filen er for stor.",status_code=413)
    if not re.search(br"<(?:!doctype\s+html|html(?:\s|>))",bytes(body[:4096]),re.I):
        return PlainTextResponse("Filen er ikke HTML.",status_code=400)
    try:
        bytes(body).decode("utf-8")
        await run_in_threadpool(bank_save,store,name,bytes(body))
    except UnicodeError:
        return PlainTextResponse("HTML-filen må være UTF-8.",status_code=400)
    except Exception:
        return PlainTextResponse("Lagring mislyktes.",status_code=503)
    return PlainTextResponse("Lagret")

async def presentation(request, store):
    try:
        data = await run_in_threadpool(bank_read,store)
    except Exception:
        return PlainTextResponse("Presentasjonen er utilgjengelig.",status_code=503)
    if not data:
        return PlainTextResponse("Ingen presentasjon er lastet opp.",status_code=404)
    # Uploaded HTML must not execute with the admin site's origin or read admin credentials/data.
    # The IDR109 bank is intended to be a self-contained offline HTML file.
    return Response(data,media_type="text/html",headers={
        "Content-Security-Policy": "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-downloads; default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob:; style-src 'unsafe-inline'; img-src data: blob:; font-src data: blob:; media-src data: blob:; frame-src data: blob: about:; worker-src blob:; connect-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        "Content-Disposition":"inline",
    })
