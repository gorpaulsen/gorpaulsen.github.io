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
Global stenging er aktiv ved første oppstart. Alle 18 ressursregler starter som administrator og status ikke klassifisert. Når global stenging slås av blir forsiden offentlig. Velg tilgang og status, og lagre.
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