# Uavhengig faglig og teknisk kontroll – høydemodul v7.2
Dato: 2026-12-03. Status: ÅPEN – Claude-kontroll ikke utført.
Frys versjonen før kontroll: cce4b8d5be2216665942eb437075e335b27d2e3c
Kode: https://github.com/gorpaulsen/gorpaulsen.github.io/blob/cce4b8d5be2216665942eb437075e335b27d2e3c/utholdenhet/index.html (fane 14, id view-hydrering, siste script).
Tidligere versjon: ccda64086ae139bf659d2a6b9934fe19085ca51e.

## Instruks til Claude
Vær uavhengig faglig revisor. Ikke anta at ChatGPTs tall er riktige. Regn fra kildene først, deretter kontroller kode og forventede tall. Ikke endre produksjonskode før kontrollrapporten foreligger. Bruk originalpublikasjoner; marker fulltekst vs sammendrag. Krip-PDF må legges ved separat av bruker (ikke publisert i repo).

### A. Kildeaudit
1. Krip et al. 1997, DOI 10.1097/00005768-199711000-00013. Kontroller tabell 2, metode og resultattekst mot abstract. Var tappevolum 500 ml fullblod? Estimert BV 6499→6014 ml? Qmax 32,0→27,3 L/min? Relativ VO2max 64,1→55,8 ml/kg/min hos trente, 41,5→44,4 hos utrente? Beregn prosentene selv. Vurder relativ vs absolutt VO2max, usikker kroppsmasse, n=6, konfundering av Hb-masse, rekkefølge, tidsforløp, beregnet diastolisk fyllingsrate SV/DT og manglende EDV/EF. Ikke behandle Q-respons som validert plasmaeffekt.
2. Mora-Rodríguez et al. 2015, DOI 10.1111/sms.12316, tabell 2: total vanntap og vann fra plasma ved 0, 1, 4 timer. Kontroller enheter, estimert utgangs-PV, vann vs volum, kg vs liter, og om skaleringen fra varmearbeid kan overføres til høyde.
3. Saunders et al. 2013, DOI 10.1136/bjsports-2013-092841. Kontroller om absolutt eller relativ VO2 benyttes, regressjonsutvalg, 0,62 gjennom origo, 0,48 med fritt konstantledd, R²=0,15, konfidensintervaller, kausalitet og individuell prediksjon. Undersøk dobbelttelling ved kombinasjon med BV.

### B. Matematikk og fysiologi
Utgangspunkt: masse 70 kg, TBW 42 L (antatt), tHb 1000 g, [Hb] 150 g/L, VO2max 5000 ml/min, CR 180 ml/kg/km, utnytting 1, 3 km. MCHC 340 g/L. A: netto vanntap 1,5 L, uendret tHb. B: +50 g tHb, uendret netto masse og PV.
Rekonstruer Fick, BV/RCV/PV, VO2 og løpstid med enhetskontroll. Hybrid: c=(1−27,3/32)/0,485 L⁻¹; A: VO2ratio=(1−c·PVtap)/(1−PVtap/BV0); B: VO2ratio=1+s·ΔHb/tHb0. s=0,62. Vurder om antakelsene er fysiologisk konsistente, inkludert metning, ekstraksjon, HR, viskositet, etterlast og kroppsmasse/løpsøkonomi. Beregn kritisk PVtap og begge kryssingsretninger; den inverse vekttapsberegningen holder A-VO2/PV fast og er ikke en hydreringskurve. Undersøk om lineær Q-respons kontra relativ potensrespons alpha≈2,05 bør være separate sensitivitetsvalg.
Test også massetapets sammensetning og skill fysiologiske begrensninger fra ren algebra. Ikke anbefal dehydrering.

### C. Teknisk kontroll
Kjør fane 14 i reell nettleser (desktop/mobil). Kontroller konsoll, rendering, SVG-akser, kurver, markører, tabell, tastatur, responsivitet, reset, manuell PV, tidsvalg, ugyldige verdier, nullendringer, k/s=0, α=0/1/2, ekstreme verdier, kryssing utenfor intervallet, og at andre faner fungerer. Sjekk at inaktive parametere ikke feiltolkes. Ikke bare les kildekode.
Kontroller med uavhengig implementasjon (Python/R) og sammenlign med faktisk UI.
### D. ChatGPTs referanseverdier (se først etter egen beregning)
Baseline 453,6 s. A uten VO2-effekt 443,88 s. Empirisk k=4: +50 g gir 436,153846 s; kryss 27,372263 g og betinget 2,692308 kg. Hybrid: PVtap 0,297272727 L, VO2 A 4,762229117 L/min, A 466,042256 s, B 439,961203 s, kritisk PV 137,319208 ml. Ved 1 og 4 t: 455,847049 og 449,189169 s. Alpha fra Krip-gruppemidler 2,048128. Alle er modellberegninger.
ChatGPT kjørte ti funksjons-/regresjonskontroller med simulert DOM, ikke en nettleser. En eksisterende scope-feil i crossing ble rettet. Visuell nettlesertest gjenstår.
### E. Leveranse
Skriv rapport med PASS/FAIL/UKLART per påstand, kildeside/tabell, uavhengige tall, avvik, konsekvens, alvorlighetsgrad og konkrete endringsforslag. Skille mellom nødvendige feilrettinger og modellutvidelser. Lagre rapport i utholdenhet/CLAUDE_REVIEW_v7.2_RESULT.md, eller send som egen fil dersom repo ikke kan redigeres. Ikke gi samlet godkjenning før kritiske avvik er avklart.
