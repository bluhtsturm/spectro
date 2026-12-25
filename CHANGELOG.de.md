# Changelog

*[English version](CHANGELOG.md)*

Alle nennenswerten Änderungen. Das Format folgt lose
[Keep a Changelog](https://keepachangelog.com/de/1.1.0/), die Versionierung
[SemVer](https://semver.org/lang/de/).

Die Analyseversion (`ANALYSIS_VERSION` in `app/core.py`) wird erhöht, sobald
sich Messung oder Bewertung ändern. Cache und Ergebnisablage werden dadurch
ungültig, damit nach einem Update keine alten Bewertungen ausgeliefert werden.

## [1.3.0] – 25.12.2026

Die Analyseversion steigt auf 14: Nullprobe, Lautheit im Ausschnitt, Gleichlauf,
Energieverteilung und der Umgang mit Stille messen jetzt anders. Scan-Ergebnisse
und Ergebnisablage werden einmal neu gerechnet. `RENDER_VERSION` steigt auf 5.

### Behoben

Datenverlust

- `-o`, `--residual` und `--csv` überschrieben eine Eingabedatei, wenn das Ziel
  auf sie zeigte, auch über Links und relative Pfade. Der Aufruf bricht jetzt
  ab, bevor etwas geschrieben wird
- Die Ergebnisablage leerte und löschte beim Start eine vorhandene Datei namens
  `.schreibprobe`

Messungen und Bewertungen

- Nullprobe: verglichen wurde die Monosumme. Vertauschte Kanäle galten damit als
  bitgenau, und bei gegenphasigem Stereo brach sie ab. Sie misst jetzt jeden
  Kanal und kommt auf denselben Wert wie das Residual. Bei breitem Stereo fällt
  die Nulltiefe dadurch etwas geringer aus als bisher
- Nullprobe und Residual: eine lange Pause in der Mitte der Datei ergab einen
  beliebigen Versatz und „kein gemeinsamer Ursprung“
- Lautheit und Spitzenpegel eines Ausschnitts enthielten noch Audio hinter
  dessen Ende
- Vergleich: bei verschieden langen Dateien zeigte ein identischer Anfang
  Unterschiede bis 38 dB. Lag eine laute Stelle nur in einer der beiden,
  verschob das außerdem die ganze Differenz und den gefundenen Versatz
- Digitale Stille galt als vollbandig bis zur Nyquist-Frequenz. Sie hat jetzt
  ein eigenes Muster (`stille`) und keine Bandbreite; ein Transcode mit langer
  Pause wird wieder als solcher erkannt
- Energieverteilung: Bins knapp unter einer Bandgrenze zählten im Band darüber
- Gleichlauf: eine Schwankung um 6 Hz verlor zwischen Wow und Flutter bis zu
  einem Viertel ihres Werts
- Das Ende einer Aufnahme, das kein volles FFT-Fenster mehr füllte, fehlte in
  Bild und Bericht

Bild

- Differenzbild: schmale Stellen, an denen A leiser ist als B, verschwanden
- Der Untertitel nannte mitunter eine andere Bandkante als der Bericht

Weboberfläche und API

- Eine späte Antwort von Nullprobe, Residual oder Störungssuche landete beim
  inzwischen gewählten Dateipaar, samt Versatz für das A/B-Hören
- Nach einem Ladefehler ließ sich das Bild der vorigen Datei weiter speichern
- Der Wechsel zur Einzelanalyse ließ das Vergleichsbild stehen
- A/B-Hören: der sample-genaue Versatz wurde auf Millisekunden gerundet
- Wurde eine Datei während des Vergleichs ersetzt, galten die alten Kennzahlen
  für die neue Fassung
- Reine Messungen über die API lösten das Aufräumen des Caches nie aus

Kommandozeile

- `--scan --json` hängte mit `--csv` oder `--prune` Text an das JSON an
- `--quiet` gab Ergebnisse von `--lowfreq`, `--wow`, `--sweep` und `--clicks`
  trotzdem aus
- Scans mit `--seconds 5.1` und `5.9` teilten sich ein Ergebnis

Veröffentlichung

- Das Image bekam seine Tags, bevor geprüft war, ob es auf beiden Plattformen
  startet

### Geändert

- Fehlt eine mit `--null` oder `--residual` verlangte Ausgabe, ist der
  Rückgabewert 1 statt 0, und die Meldung steht auf der Fehlerausgabe
- FastAPI 0.165.0, uvicorn 0.55.0, numpy 2.5.5 und python-multipart 0.0.34; alle
  Messungen liefern dieselben Ergebnisse wie vorher. FastAPI bringt
  `opentelemetry-api` mit, im Image werden damit keine Daten verschickt

## [1.2.0] – 25.12.2026

Die Analyseversion steigt auf 13: Bandbreite, Urteile zu hochgerechneten
Dateien, Störungssuche und Dauertöne messen jetzt anders. Scan-Ergebnisse und
Ergebnisablage werden einmal neu gerechnet. `RENDER_VERSION` steigt auf 4.

### Behoben

Messungen und Bewertungen

- Signalbandbreite: lag der Rauschboden einer Datei über etwa −93 dB, wurde
  sie immer bis zur Nyquist-Frequenz angegeben. Die Glättung füllte am Rand
  mit Nullen auf, und 0 dB ist Vollpegel
- Eine 96-kHz-Aufnahme in 192 kHz galt als möglicher Transcode statt als
  hochgerechnet; dasselbe bei Quellen mit 176,4 und 192 kHz
- Eine einwandfreie Datei mit einer dumpfen Stelle stand im Scan mit deren
  Kante statt mit ihrer eigenen Bandbreite
- Fenster und Spaltenzahl des Bildes verschoben die gemeldete Bandkante, im
  Vergleich auch die Länge der anderen Datei
- Störungssuche: bei 8 bis 24 kHz Abtastrate wurden Knackser übersehen, der
  Bericht meldete „keine Störungen“. Das Fenster dauerte dort zu lange, jedes
  Ereignis galt als zu breit. Ab 44,1 kHz ändert sich nichts
- Dauertöne: lag ein Ton zwischen zwei Bins und an einer Grenze des
  25-Hz-Rasters, zerfiel er in zwei Hälften und wurde nicht gemeldet
- Tonfolge: nach einem vorangestellten Bezugston fehlte die erste Stufe
- Nullprobe: eine verpolte Kopie galt als „kein gemeinsamer Ursprung“. Sie wird
  jetzt erkannt und die Verpolung genannt (neues Feld `inverted`)
- Übersteuerung: die Rate je Minute bezog sich im Ausschnitt auf die Dauer der
  ganzen Datei, eine übersteuerte Stelle fiel damit durch
- Verlustfreie Formate: weitere PCM-Varianten, eine der DSD-Varianten, DST,
  WMA Lossless und MPEG-4 ALS galten als verlustbehaftet
- Dateien, die kürzer sind als das FFT-Fenster, ergaben ein leeres Bild und ein
  Urteil über nichts; im Vergleich brachen sie ab
- 7.1: die hinteren und seitlichen Kanäle waren vertauscht beschriftet
- Eine Startzeit unter 0,0001 s wies ffmpeg ab

Bild

- Im Zoom fehlte auf log- und Mel-Achse oft jede Beschriftung; am oberen Ende
  der linearen Achse stand eine Marke, die darüber lag („20k“ bei 19,6 kHz)
- Zeitmarken wie „0:60.0“ oder „0:59“ statt „1:00“
- Dateinamen mit zwei Dollarzeichen wurden als Formel gesetzt oder ergaben
  Fehler 500

Weboberfläche und API

- Eine einzige Datei, deren Name kein UTF-8 ist, beantwortete den ganzen Ordner
  und jeden Scan mit Fehler 500. Sie wird jetzt übersprungen und protokolliert
- Anmeldung: mit einem Umlaut in Name oder Passwort kam niemand hinein
- Ein Medienordner mit der Beschriftung „Uploads“ wurde stillschweigend durch
  den Upload-Ordner ersetzt
- Ein Residual, das größer ist als `CACHE_MAX_MB`, wurde vor dem Ausliefern
  gelöscht (Fehler 500)
- Ungültige Pfade und Zahlen mit Hunderten Stellen ergaben Fehler 500
- Der Bild-Cache erkannte eine gleich große Fassung nicht, die in derselben
  Sekunde gespeichert wurde
- Scans ohne `?lang=` antworteten immer in der Voreinstellung statt nach
  `Accept-Language`
- Uploads: „alle“ markierte bei gesetztem Filter auch die ausgeblendeten
  Dateien, und die Sammellöschung entfernte sie mit
- Voreinstellungen: nach „Vinyl/Tape“ blieben andere Ansichten auf 10 bis
  2000 Hz begrenzt
- Ein Treffer im Scan wurde nach einem Ordnerwechsel im falschen Ordner gesucht;
  eine verspätete Antwort zeigte den Inhalt des vorigen Ordners
- Scan-Tabelle: eine defekte Datei brachte die Sortierung nach Text durcheinander
- Permalinks verloren Ausrichtung, Differenzbild und Differenzbereich
- Dieselbe Datei ließ sich nicht zweimal hintereinander hochladen
- Wiedergabe: nach dem Umschalten A/B begann erneutes Abspielen mitten im Bild;
  eine Nullprobe an fremdem Material verstellte den Versatz
- Strg+X schaltete A/B um, Enter auf einem Knopf zeichnete zusätzlich neu
- `LOG_LEVEL` war dokumentiert, kam über `docker-compose.yml` aber nie an

Kommandozeile und Ergebnisablage

- `--prune` löschte jede fremde JSON-Datei und jeden leeren Ordner, wenn
  `--index` auf einen anderen Ordner zeigte. Die Ablage fasst jetzt nur noch
  ihre eigenen Dateien an
- Wurde eine Datei während der Messung ersetzt, galt das alte Ergebnis für die
  neue Fassung
- `--compare` brach ab, wenn der Zielordner fehlte, und überging `--no-image`
  und `--title`
- `--json` überging `--clicks`, `--wow` und `--sweep`; sie stehen jetzt als
  `clicks`, `wowflutter` und `sweep` im Bericht
- Scheiterte `--lowfreq` oder `--clicks`, liefen die übrigen Messungen nicht mehr
- Ein Dateiname, der kein UTF-8 ist, beendete den ganzen Scan
- `--delete` ohne Eingabemöglichkeit (cron) brach mit einer Fehlerspur ab
- `--residual` legte Dateien an, die nur der eigene Benutzer lesen konnte

### Geändert

- `-o` mit mehreren Dateien ist ein Fehler: jede überschrieb das Bild der
  vorigen. Für mehrere Dateien gibt es `-d`

## [1.1.2] – 25.11.2026

Analyseversion (12) unverändert, die Ergebnisablage der Scans bleibt gültig.
`RENDER_VERSION` steigt auf 3: Vergleichsbilder mit falscher Zeitachse und
zwischengespeicherte Messergebnisse werden einmal neu gerechnet.

### Behoben

- Gleichlauf: der Normmesston 3150 Hz (und schon 1 kHz bei stärkerer
  Schwankung) wurde mit „kein ausreichend stabiler Dauerton“ abgewiesen,
  sobald er etwas Wow trug. Der Tonanteil wurde in festen ±3 Bins gemessen,
  die Schwankung verteilt die Energie des Tons aber über einige Hz. Das Umfeld
  wächst jetzt mit der Frequenz (±1 %); bei 315 Hz bleiben alle Messwerte
  gleich, Rauschen und Musik werden weiterhin abgewiesen
- Vergleich A/B: nach dem Versatzausgleich behielt die vorn beschnittene
  Fassung ihre alte Startzeit, ihr Bild wurde über die volle Dauer gestreckt.
  Zeitachse, Zoom per Aufziehen und das A/B-Hören lagen dadurch um bis zu den
  Versatz daneben
- Vergleich A/B: das Differenzbild begann im Zoom bei 0 s statt beim
  gewählten Ausschnitt
- Ein Frequenzbereich ohne Inhalt (fmin über der Nyquist-Frequenz, fmax unter
  dem Beginn der log-Achse) ergab ein Bild mit rückwärts laufender
  Frequenzachse; jetzt gibt es eine verständliche Meldung
- `nfft` hatte keine Obergrenze: eine einzige Anfrage mit `nfft=2**30` legte
  Gigabyte-große Fenster an. Erlaubt sind jetzt 32 bis 65536
- Kommandozeile: bei drei gleichnamigen Dateien (`CD1/01.flac`,
  `CD2/01.flac`, `CD3/01.flac`) überschrieb das dritte Bild das zweite
- Kommandozeile: `--delete`/`--delete-all` zählten fehlgeschlagene Löschungen
  als gelöscht und endeten trotzdem mit 0
- Ein beschädigter Eintrag der Ergebnisablage (gültiges JSON, aber kein
  Objekt) brach den ganzen Scan ab
- Der Bild-Cache antwortete mit Fehler 500, wenn das Aufräumen ein Bild genau
  zwischen Prüfung und Zugriff entfernte
- Frequenzgang aus einer Tonfolge: die Länge war anders als bei den übrigen
  Messungen nicht auf 900 s begrenzt
- Gleichlauf: die Suche nach dem Trägerton lag einen Bin daneben, wenn ein
  Bin genau auf 25 Hz fiel (bei 30 s in 48 kHz der Regelfall)
- Stereowerte: ein Abbruch beim Lesen hinterließ einen laufenden ffmpeg-Prozess

## [1.1.1] – 27.09.2026

Analyseversion (12) und `RENDER_VERSION` (2) unverändert: Scan-Ergebnisse,
Ergebnisablage und Bild-Cache bleiben gültig, nach dem Update wird nichts
neu gerechnet.

### Behoben

- Eine Ergebniskarte verschwand wieder, wenn der Bericht erst nach ihr ankam:
  wer Störungssuche, Nullprobe, Residual, Gleichlauf oder Frequenzgang
  startete, während der Bericht noch rechnete, verlor dieses Ergebnis. Der
  Bericht ersetzt jetzt nur seinen eigenen Platzhalter, und ein Bericht zu
  einem inzwischen ersetzten Bild wird verworfen
- Auf der Release-Seite brachen Sätze mitten in der Zeile um, weil GitHub dort
  jeden Zeilenumbruch des Changelogs anzeigt

### Geändert

- Die festgelegten Fassungen entstehen jetzt mit pip-compile: `requirements.in`
  und `requirements-dev.in` nennen die Untergrenzen, `requirements.txt` und
  `requirements-dev.txt` die aufgelösten Fassungen und ersetzen
  `requirements-lock.txt`. Dependabot löst bei jeder Aktualisierung alles neu
  auf, voneinander abhängige Pakete bleiben so zueinander passend – seine
  erste Aktualisierung hatte `pydantic-core` ohne `pydantic` angehoben und ließ
  sich nicht installieren
- Auch Test- und Lint-Werkzeuge sind festgelegt; eine neue Fassung von pytest
  oder ruff verändert die CI nicht mehr von selbst
- numpy 2.5.3 und contourpy 1.4.0; alle Messungen liefern dieselben Ergebnisse
  wie vorher
- GitHub Actions in ihren Node-24-Fassungen: `checkout` 7, `setup-python` 7,
  `upload-artifact` 7, `setup-qemu-action` 4, `setup-buildx-action` 4,
  `login-action` 4, `metadata-action` 6, `build-push-action` 7. Dependabot
  fasst Actions-Aktualisierungen jetzt in einem Pull Request zusammen

### Neu

- Jeder Tag legt auch seine Release-Seite auf GitHub an, aus dem passenden
  Abschnitt beider Changelogs (Englisch oben, Deutsch darunter). Für ältere
  Tags legt der Workflow *Release-Seite* sie von Hand an
- Probe der Veröffentlichung: Pull Requests, die den Workflow *Release*, das
  Dockerfile oder die festgelegten Fassungen ändern, bauen das Image für amd64
  und arm64 ohne es zu veröffentlichen und starten beide – arm64 emuliert mit
  QEMU. Bisher wurde das arm64-Image nie gestartet, und ein kaputter Bau fiel
  erst beim nächsten Tag auf. Von Hand gestartet ist *Release* jetzt ebenfalls
  eine Probe; vorher veröffentlichte es den aktuellen Stand von main als
  `latest`

## [1.1.0] – 26.09.2026

Analyseversion unverändert (12): Scan-Ergebnisse und die Bewertung einzelner
Dateien bleiben gleich, die Ergebnisablage der Oberfläche muss nicht neu
gerechnet werden. Der Bild-Cache wird einmal neu gefüllt (neue
`RENDER_VERSION`). Scans der Kommandozeile legen ihre Ergebnisse jetzt unter
dem Scan-Ordner ab statt unter `cli` und rechnen deshalb einmal neu;
`--prune` räumt die alten Einträge weg.

### Behoben

- `--cutoff` auf der Kommandozeile urteilte bei der FFT-Größe des Bildes
  (Standard 2048) statt bei der Bezugsauflösung 4096 und konnte deshalb
  anders ausfallen als Oberfläche und `--json`
- Das Bandurteil übernahm ein vorhandenes Spektrum auch dann, wenn es aus
  einem einzelnen Kanal oder mit anderer Überlappung entstanden war
- Die Kennzahlen eines Vergleichs wurden neu gerechnet, sobald sich nur die
  Darstellung änderte (Differenzbereich, Differenzbild aus, Farbskala,
  Bildgröße); sie liegen jetzt unabhängig davon im Cache
- Residual und Cache-Dateien werden über eine eigene Zwischendatei
  geschrieben: ein Abbruch oder zwei gleichzeitige Anfragen hinterlassen keine
  halbe Datei mehr, die danach als gültig ausgeliefert würde
- Die Energieverteilung zählte die Grenzfrequenzen doppelt, die Anteile
  ergaben zusammen etwas mehr als 100 %
- Der CSV-Export der Oberfläche hatte zwei unübersetzte Spaltenköpfe
- `numpy>=2.0` als Mindestversion: die Gleichlaufmessung nutzt
  `np.trapezoid`, das es vorher nicht gab
- Uploads werden beim Empfang geprüft und direkt in den Upload-Ordner
  geschrieben. Vorher landete jede Datei erst vollständig auf dem tmpfs des
  Containers – also im Arbeitsspeicher –, bevor das Größenlimit griff
- Upload-Namen mit führendem Punkt waren unsichtbar und ließen sich über die
  Oberfläche nicht löschen; gleichnamige Uploads zur selben Zeit konnten sich
  überschreiben
- Ein gesetztes `AUTH_PASS` ohne `AUTH_USER` schaltete die Anmeldung still ab
- Bilder wurden als `public` einen Tag lang gecacht: hinter der Anmeldung
  durften Proxys sie speichern, und eine geänderte Datei blieb im Browser alt.
  Jetzt `private` mit `ETag`, der Browser fragt nach und bekommt 304
- Symlinks aus einem Medienordner heraus erschienen im Browser (und scheiterten
  beim Öffnen) und wurden vom Scan analysiert; jetzt gilt überall dieselbe Regel
- NaN und Unendlich als Parameter endeten als Serverfehler statt als 400
- Jeder Scan brachte seine eigene Parallelitätsgrenze mit, die Wiedergabe gar
  keine: zwei Scans und ein paar Wiedergaben vervielfachten die ffmpeg-Läufe
- Die Oberfläche richtete ihre Sprache allein nach dem Browser und ignorierte
  `LANG_DEFAULT`; jetzt entscheidet der Server wie für die Bewertungen
- Fehler beim Löschen von Uploads wurden in der Oberfläche verschluckt
- Meldungen der Parameterprüfung und einige Fehler aus dem Kern waren nur
  deutsch; Hilfe und Ausgaben der Kommandozeile ebenso
- Der Scan der Kommandozeile brach bei einem unerwarteten Fehler in einer
  einzelnen Datei komplett ab, und verschiedene Scan-Ordner teilten sich in der
  Ergebnisablage einen Schlüssel

### Geändert

- Die Störungssuche arbeitet streamend: zehn Minuten in 44,1 kHz brauchen
  31 MB statt 2,5 GB und sind siebenmal so schnell
- Das Residual rechnet blockweise: fünf Minuten 96 kHz Stereo brauchen 630 MB
  statt 3,1 GB. Die Länge ist wie dokumentiert auf `max_seconds` begrenzt,
  auch wenn eine längere `duration` angefragt wird
- Bildzeilen, die mehrere FFT-Bins abdecken, zeigen den lautesten davon statt
  einer Stichprobe. Bei FFT 16384 fielen vorher 14 von 15 Bins durch, ein
  schmaler Ton war je nach Lage sichtbar oder nicht. Rauschen wirkt bei großer
  FFT dafür etwas heller; die Standardansicht (FFT 2048, linear) ist unverändert
- Die Bandkantensuche rechnet vektorisiert: dasselbe Ergebnis, dreimal so
  schnell – der Sammlungs-Scan wird dadurch spürbar schneller
- Bericht, Nullprobe, Störungssuche, Tiefton, Gleichlauf und Frequenzgang
  landen im Cache, mit einem Schlüssel nur aus den Parametern, die das Ergebnis
  ändern. Vorher dekodierte jede Änderung der Farbskala die Datei fünfmal neu
- Dateizugriffe des Scans, der Ablage und des Caches laufen außerhalb der
  Ereignisschleife; der Cache wird höchstens alle 30 Sekunden aufgeräumt
- Die Scan-Grenze gilt über alle Scans gemeinsam (`SCAN_JOBS`), die Wiedergabe
  hat eine eigene (`MAX_STREAMS`)
- Image und CI installieren feste Fassungen aus `requirements-lock.txt`;
  Dependabot hält sie, die Actions und das Basis-Image aktuell.
  `python-multipart>=0.0.18`

### Neu

- A/B-Umschalten beim Hören im Vergleich (Knopf oder Taste `X`): es geht an
  derselben musikalischen Stelle weiter, mit Versatzausgleich – sample-genau,
  sobald die Nullprobe gelaufen ist
- Anhebung des Residuals in dB direkt in der Oberfläche
- Upload-Fortschritt je Datei; die Oberfläche lädt Dateien einzeln hoch
- Ergebnisablage aufräumen: `POST /api/index/prune` und `--prune` entfernen
  Einträge zu gelöschten, geänderten oder nicht mehr eingebundenen Dateien und
  aus älteren Analyseversionen
- `--jobs` für den Scan der Kommandozeile (Standard: halbe CPU-Zahl)

## [1.0.1] – 13.09.2026

Analyseversion unverändert (12).

### Behoben

- Die Ergebnisablage prüfte nur, ob sich ihr Ordner anlegen ließ. Ein
  vorhandener, aber schreibgeschützter Ordner galt deshalb als nutzbar: die
  Ablage meldete sich aktiv, verwarf aber jeden Eintrag, und jeder Scan rechnete
  alles neu, ohne dass es auffiel. Beim Start schreibt sie jetzt eine Probedatei
- Ein unbrauchbarer Ablagepfad schaltete die Ablage ganz ab. Jetzt weicht sie
  auf `~/.cache/spectro/index` aus und schreibt eine Warnung ins Protokoll

### Geändert

- CI und Release nutzen `actions/checkout@v5` und `actions/setup-python@v6`

## [1.0.0] – 12.09.2026

Erste Fassung. Analyseversion 12.

### Enthalten

- Spektrogramme mit linearer, logarithmischer und Mel-Achse, Zoom in Zeit und
  Frequenz, Wiedergabe des sichtbaren Ausschnitts
- Bandkanten-Analyse mit Steilheitsprüfung, Erkennung hochgesampelter Dateien
  über den Stoppbandbeginn
- Vergleich A/B mit Differenzbild, automatischem Versatzausgleich, Nullprobe
  und hörbarem Residual samt Zerlegung
- Störungssuche mit Bassgegenprobe, Tieftonanalyse (Rumpeln, Netzbrumm),
  Dauerton-Erkennung
- Messwerte nach EBU R128, echte Bittiefe, Stereo-Kennzahlen
- Gleichlaufmessung an einem Messton: Drehzahlabweichung, Wow und Flutter
- Sammlungs-Scan mit Ergebnisablage und Ereignisstrom, CSV-Export
- Weboberfläche, HTTP-API und Kommandozeilenwerkzeug, deutsch und englisch
- Upload-Verwaltung: auswählen und sammelweise löschen, auch über die CLI
- 226 Tests, alle Prüfsignale werden mit ffmpeg erzeugt, darunter zwölf
  Oberflächentests im echten Browser

### An echtem Material kalibriert

Die Schwellen stammen aus Messungen an Rips von Schallplatte und Tonband, an
Leerlaufmitschnitten der Aufnahmekette und an zwei Encoder-Leitern aus je zehn
Fassungen zweier Quellen. [CALIBRATION.de.md](CALIBRATION.de.md) dokumentiert jede Zahl samt der
Fehlschlüsse, die dahinterstecken.

### Bekannte Grenzen

- Verlustbehaftete Quellen ohne Encoder-Tiefpass lassen sich am Spektrum nicht
  nachweisen. Über zwei Leitern wurden acht bzw. neun von zehn Fassungen
  erkannt. AAC 256 begrenzt bei 96,9 % der Nyquist-Frequenz und ist dort nicht
  vom Antialiasing-Filter eines Wandlers zu unterscheiden (CALIBRATION.de.md,
  Abschnitte 2 und 11)
- Die Schwellen sind an einer überschaubaren Zahl echter Aufnahmen kalibriert
