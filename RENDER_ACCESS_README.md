# NIV tilgangsstyring v1
Utviklingsgren. Eksisterende main og render-private skal ikke endres ved utprøving.

## Render
Bruk Web Service / Python 3 / branch render-access-v1.
Build: `pip install starlette uvicorn 'psycopg[binary]'`
Start: `uvicorn render_access:app --host 0.0.0.0 --port $PORT`
Health check: /healthz

Environment:
- NIV_USERNAME (default niv), NIV_PASSWORD (min 16 tegn): administrator.
- NIV_VIEW_USERNAME og NIV_VIEW_PASSWORD (min 16 tegn): valgfri felles brukerkonto. Begge må settes, og må være forskjellige fra administratorens.
- NIV_DATABASE_URL: PostgreSQL-tilkoblingsstreng fra en separat varig database; bruk TLS (sslmode=require eller verify-full) ved ekstern database.
- Alternativt NIV_SQLITE_PATH: absolutt sti på en faktisk varig, montert disk. Ikke bruk lokal SQLite på Render Free, hvor filer forsvinner ved omstart.
- Konfigurer bare én databasetype. Ingen database eller feil ved lesing medfører at alle ressurser er stengt for andre enn administrator, og lagring er deaktivert eller avvist.

Ikke legg passord eller tilkoblingsstrenger i Git, chat eller skjermbilder.
Åpne /admin med administratorens eksisterende brukernavn og passord.
Global stenging er aktiv ved første oppstart. Alle 19 ressursregler starter som administrator og status ikke klassifisert. Når global stenging slås av blir forsiden offentlig. Velg tilgang og status, og lagre.
De åtte undermodellene har egne regler, ikke arvede regler. En offentlig oversiktsside åpner derfor ikke beskyttede undermodeller. En undermodell kan også gjøres offentlig uten at oversikten er offentlig.
Status er kun redaksjonell metadata. /healthz er offentlig, uten innhold.
Felles brukerkonto er ikke individuelle konti, ingen registrering, ingen individuell sporing eller passordgjenoppretting. Bruk inkognitovindu for å teste en annen rolle; HTTP Basic kan lagres i nettleserens sesjon.
Forsiden viser modellnavn også for stengte ressurser.
En eksisterende offentlig GitHub-kopi, fork, cache eller tidligere nedlastet fil påvirkes ikke av Render-sperren.
Render Free støtter ikke persistent disk. Gratis Render Postgres utløper etter 30 dager. Ekstern varig PostgreSQL (f.eks. Neon) eller betalt disk/database er mulige alternativer. Ikke opprett betalte tjenester uten godkjenning.
Bruk egen tom database til regler. Tabellen niv_policy inneholder tilgang, status og revisjonsnummer; ingen brukerpassord.
For å reversere: behold eksisterende Render-konfigurasjon dokumentert; velg render-private og tidligere startkommando. Denne grenen skal ikke publiseres på GitHub Pages.

## Test
`python -m pip install starlette uvicorn httpx 'psycopg[binary]'`
`python -m unittest -v test_render_access`
Testene bruker midlertidig SQLite, og valgfri isolert PostgreSQL-database med navn niv_access_test, via NIV_TEST_DATABASE_URL. Bruk aldri produksjonsdatabasen til testen.
GitHub Actions kjører regresjonstestene på utviklingsgrenen. Test separat i nettleser etter deploy, inkludert direkte URL til en beskyttet JS-datafil, feil passord, begge roller, lagring og restart. Kontroller også at tredjepartslenker ikke gir alternative offentlige kopier. Ingen endringer i DNS før dette er verifisert.

## IDR109 (privat studentfil)
Ressursen `idr109` er én fil utenfor checkout, ikke en mappe. Den er stengt (administrator) til regelen endres i /admin; eksisterende lagrede regler får `idr109` lagt til som administrator/ikke klassifisert, uten at andre regler endres.
Ved oppstart henter `idr109_payload.py` fila fra et privat repo på en låst commit og kontrollerer SHA-256; `/idr109/` leveres bare når fila har forventet hash. Feil gir 404 på `/idr109/` og skjult inngang på forsiden, mens resten virker.
Environment (Render, aldri Git): `NIV_IDR109_REPO`, `NIV_IDR109_REF` (full commit-SHA), `NIV_IDR109_PATH` (standard `idr109-student.html`), `NIV_IDR109_SHA256`, `NIV_IDR109_FILE` (absolutt sti utenfor checkout som slutter på `idr109-student.html`, f.eks. `/tmp/niv-idr109/idr109-student.html`) og `NIV_IDR109_TOKEN` (finkornet token, kun payload-repoet, Contents: read-only).
Tilbakerulling: sett `NIV_IDR109_REF` og `NIV_IDR109_SHA256` til en tidligere linje i payload-repoets `RELEASES.md` og start på nytt. Lærerfasit og undervisermateriale skal aldri ligge i payload-repoet.

## Undervisningsdashbord (administrator)
Åpne `/admin/undervisning`, lenket fra `/admin`. Bruk eksisterende administratorinnlogging.
Dashbordet leser et privat grunnoppsett fra den nye, valgfrie miljøvariabelen
`NIV_TEACH_DASHBOARD_DEFAULTS` (JSON-objekt med ressursnøkler og `url`/`version`).
Drive-lenker legges aldri i den offentlige kildekoden. Endringer i dashbordet
lagres i den separate tabellen `niv_teaching_dashboard`, med revisjonskontroll.
Tilgangspolicyen `niv_policy` endres ikke.

En selvstendig, godkjent HTML-presentasjon (UTF-8, maks 14 MiB) kan lastes opp av
administrator og åpnes direkte fra dashbordet. Filen lagres komprimert i
`niv_teaching_bank`, og SHA-256 verifiseres ved lesing. Den leveres fra et
administratorbeskyttet endepunkt med nettlesersandkasse, uten samme origin.
Banken skal ikke kreve eksterne nettressurser; test interaktivitet/fullskjerm
ved hver ny versjon. Studentportalen og dens repo, hash og versjon er uendret.
Opplasting erstatter kun den aktive undervisningskopien, ikke kildefila i Drive.
Ingen ny betalt tjeneste opprettes.

Test: `python -m unittest -v test_render_access test_idr109_access test_styrke_access test_teaching_dashboard`.
