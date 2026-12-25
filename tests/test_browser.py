"""Oberflächentests im echten Browser.

Das Frontend hat über tausend Zeilen JavaScript, und ein Tippfehler darin geht
durch jede Python-Prüfung hindurch. Diese Tests starten die Anwendung, laden
sie in einem Chromium und sammeln dabei sämtliche Konsolen- und Seitenfehler
ein – ein einziger davon lässt den Test scheitern.

Sie überspringen sich selbst, wenn Playwright oder der Browser fehlen, damit
die übrige Suite überall läuft.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

try:
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright
except ImportError as e:                       # auch ein kaputter Import zählt
    pytest.skip(f"Playwright nicht verfügbar: {e}", allow_module_level=True)

WURZEL = Path(__file__).resolve().parents[1]


def freier_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def dienst(tmp_path_factory, request):
    """Startet die Anwendung mit eigenen Ordnern auf einem freien Port."""
    basis = tmp_path_factory.mktemp("browser")
    medien = basis / "medien"
    medien.mkdir(parents=True)
    for name in ("fullband", "lossy", "clicks"):
        quelle = Path(request.getfixturevalue(name))
        shutil.copy(quelle, medien / quelle.name)

    port = freier_port()
    umgebung = {
        **os.environ,
        "MEDIA_DIRS": f"Proben={basis / 'medien'}",
        "UPLOAD_DIR": str(basis / "uploads"),
        "CACHE_DIR": str(basis / "cache"),
        "SIDECAR_DIR": str(basis / "index"),
        "PYTHONPATH": str(WURZEL),
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.web:app", "--port", str(port),
         "--log-level", "warning"],
        cwd=str(WURZEL), env=umgebung,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

    import urllib.error
    import urllib.request
    for _ in range(60):
        if proc.poll() is not None:
            fehler = proc.stderr.read().decode(errors="replace")[-800:]
            pytest.fail(f"Dienst beendete sich beim Start:\n{fehler}")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1)
            break
        except (urllib.error.URLError, OSError):
            time.sleep(0.5)
    else:
        proc.terminate()
        pytest.fail("Dienst wurde nicht rechtzeitig erreichbar")

    yield f"http://127.0.0.1:{port}"
    proc.terminate()
    proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(args=["--no-sandbox"])
        except PlaywrightError as e:
            pytest.skip(f"Chromium nicht verfügbar: {str(e)[:120]}")
        yield b
        b.close()


class Seite:
    """Kapselt eine Browserseite samt gesammelter Fehler."""

    def __init__(self, browser, basis, lang="de", breite=1400, hoehe=950):
        self.fehler: list[str] = []
        self.page = browser.new_page(viewport={"width": breite, "height": hoehe})
        self.page.on("pageerror", lambda e: self.fehler.append(f"pageerror: {e}"))
        self.page.on("console", lambda m: self.fehler.append(f"console: {m.text}")
                     if m.type == "error" else None)
        self.page.goto(f"{basis}/?lang={lang}", wait_until="networkidle")
        self.page.wait_for_timeout(400)

    def datei_waehlen(self, teil, slot=None):
        if slot:
            self.page.click(f".item:has-text('{teil}') .pick button:has-text('{slot}')")
        else:
            self.page.click(f".item:has-text('{teil}') .nm")

    def warte_auf_bild(self, timeout=60000):
        self.page.wait_for_selector("#viewer:not([hidden])", timeout=timeout)
        self.page.wait_for_function(
            "() => { const i = document.getElementById('spec');"
            " return i && i.src && i.naturalWidth > 100; }", timeout=timeout)

    def schliessen(self):
        self.page.close()


@pytest.fixture
def seite(browser, dienst):
    s = Seite(browser, dienst)
    yield s
    assert not s.fehler, s.fehler
    s.schliessen()


class TestGrundfunktion:
    def test_seite_laedt_ohne_fehler(self, seite):
        assert seite.page.locator("#render").inner_text() == "Analysieren"
        assert seite.page.locator("#listing .item").count() >= 1

    def test_statische_texte_werden_eingesetzt(self, seite):
        """Kein Element darf seinen Übersetzungsschlüssel anzeigen."""
        roh = seite.page.evaluate(
            "() => [...document.querySelectorAll('[data-i18n]')]"
            ".map(e => e.textContent).filter(t => /^[a-z]+\\.[a-zA-Z]+$/.test(t))")
        assert roh == [], roh

    def test_einzelanalyse_zeichnet_und_berichtet(self, seite):
        seite.datei_waehlen("fullband")
        seite.warte_auf_bild()
        seite.page.wait_for_selector("#report .card", timeout=60000)
        titel = seite.page.locator("#report .card h3").all_inner_texts()
        assert any("DATEI" in t.upper() for t in titel), titel

    def test_geometrie_kommt_mit_dem_bild(self, seite):
        seite.datei_waehlen("fullband")
        seite.warte_auf_bild()
        boxen = seite.page.evaluate("() => state.boxes")
        assert boxen and 0 < boxen[0]["x0"] < boxen[0]["x1"] < 1


class TestBedienung:
    def test_aufziehen_zoomt_in_zeit_und_frequenz(self, seite):
        seite.datei_waehlen("fullband")
        seite.warte_auf_bild()
        rahmen = seite.page.locator("#imgwrap").bounding_box()
        seite.page.mouse.move(rahmen["x"] + rahmen["width"] * 0.3,
                              rahmen["y"] + rahmen["height"] * 0.75)
        seite.page.mouse.down()
        seite.page.mouse.move(rahmen["x"] + rahmen["width"] * 0.6,
                              rahmen["y"] + rahmen["height"] * 0.35, steps=8)
        seite.page.mouse.up()
        # Der Zoomtext erscheint erst, wenn das neue Bild da ist
        seite.page.wait_for_function(
            "() => document.getElementById('zoominfo').textContent.trim().length > 0",
            timeout=90000)
        text = seite.page.locator("#zoominfo").inner_text()
        assert "–" in text and "kHz" in text, text

        seite.page.keyboard.press("Escape")
        seite.page.wait_for_function(
            "() => document.getElementById('zoominfo').textContent.trim() === ''",
            timeout=90000)

    def test_vergleich_mit_nullprobe(self, seite):
        seite.page.click("#mode-compare")
        seite.page.wait_for_timeout(300)
        seite.datei_waehlen("fullband", "A")
        seite.page.wait_for_timeout(1500)
        seite.datei_waehlen("lossy", "B")
        seite.warte_auf_bild()
        seite.page.wait_for_selector("#report .card", timeout=90000)
        seite.page.click("#nulltest")
        seite.page.wait_for_selector("#nullcard", timeout=90000)
        assert "dB" in seite.page.locator("#nullcard").inner_text()

    def test_scan_zeigt_fortschritt_und_endet(self, seite):
        seite.page.click("#scan")
        seite.page.wait_for_selector("table.scan tbody tr", timeout=90000)
        seite.page.wait_for_function(
            "() => scanData && scanData.laufend === false", timeout=180000)
        zeilen = seite.page.locator("table.scan tbody tr").count()
        assert zeilen >= 2, zeilen

    def test_stoerungssuche_liefert_zeitmarken(self, seite):
        seite.datei_waehlen("clicks")
        seite.warte_auf_bild()
        seite.page.click("#clicks")
        seite.page.wait_for_selector("#clickcard", timeout=90000)
        assert seite.page.locator("#events button").count() >= 1

    def test_spaeter_bericht_loescht_keine_karten(self, seite):
        """Kommt der Bericht erst nach der Störungssuche an, bleibt ihre Karte
        stehen – vorher leerte er den ganzen Berichtsbereich."""
        gehalten = []
        seite.page.route("**/api/report?*", lambda route: gehalten.append(route))
        seite.datei_waehlen("clicks")
        seite.warte_auf_bild()
        seite.page.click("#clicks")
        seite.page.wait_for_selector("#clickcard", timeout=90000)
        assert gehalten, "Bericht wurde nicht abgefangen"
        for route in gehalten:
            route.continue_()
        seite.page.wait_for_function(
            "() => { const c = document.querySelector('#report .card');"
            " return c && c.id !== 'clickcard' && c.querySelector('.kv'); }",
            timeout=90000)
        assert seite.page.locator("#clickcard").count() == 1


class TestSprache:
    def test_englische_oberflaeche(self, browser, dienst):
        s = Seite(browser, dienst, lang="en")
        try:
            assert s.page.locator("#render").inner_text() == "Analyse"
            assert s.page.locator("#mode-compare").inner_text() == "Compare A/B"
            assert not s.fehler, s.fehler
        finally:
            s.schliessen()

    def test_umschalten_wechselt_die_sprache(self, browser, dienst):
        s = Seite(browser, dienst, lang="de")
        try:
            s.page.select_option("#lang", "en")
            s.page.wait_for_function(
                "() => document.getElementById('render').textContent === 'Analyse'",
                timeout=30000)
            assert not s.fehler, s.fehler
        finally:
            s.schliessen()


class TestDarstellung:
    def test_schmales_display(self, browser, dienst):
        """Auf dem Telefon muss die Bedienung erreichbar bleiben."""
        s = Seite(browser, dienst, breite=390, hoehe=844)
        try:
            s.datei_waehlen("fullband", "A")
            s.warte_auf_bild()
            breite = s.page.evaluate(
                "() => document.getElementById('spec').getBoundingClientRect().width")
            assert breite <= 390
            assert not s.fehler, s.fehler
        finally:
            s.schliessen()


class TestUploadsLoeschen:
    """Auswahl und Sammellöschung in der Oberfläche."""

    def test_auswahl_und_sammelloeschung(self, browser, dienst, fullband):
        import urllib.request
        s = Seite(browser, dienst)
        try:
            # drei Dateien über die API hochladen, dann in der Oberfläche löschen
            daten = fullband.read_bytes()
            for name in ("u1.flac", "u2.flac", "u3.flac"):
                grenze = "----spectro"
                koerper = (
                    f"--{grenze}\r\nContent-Disposition: form-data; name=\"files\";"
                    f" filename=\"{name}\"\r\nContent-Type: audio/flac\r\n\r\n"
                ).encode() + daten + f"\r\n--{grenze}--\r\n".encode()
                req = urllib.request.Request(
                    f"{dienst}/api/upload", data=koerper, method="POST",
                    headers={"Content-Type": f"multipart/form-data; boundary={grenze}"})
                urllib.request.urlopen(req).read()

            s.page.select_option("#root", "uploads")
            s.page.wait_for_selector("#uploadbar", timeout=30000)
            kaesten = s.page.locator("#listing .upsel")
            assert kaesten.count() >= 3

            kaesten.nth(0).click()
            kaesten.nth(1).click()
            assert "2" in s.page.locator("#uploadbar").inner_text()

            s.page.on("dialog", lambda d: d.accept())
            s.page.click("#up-del")
            s.page.wait_for_function(
                "() => document.querySelectorAll('#listing .upsel').length === 1",
                timeout=30000)

            s.page.click("#up-clear")
            s.page.wait_for_function(
                "() => document.querySelectorAll('#listing .upsel').length === 0",
                timeout=30000)
            assert not s.fehler, s.fehler
        finally:
            s.schliessen()


class TestHoeren:
    def test_ab_umschalten_im_vergleich(self, seite):
        """Die Umschaltung wählt die andere Datei und springt an dieselbe
        Stelle - verschoben um den Versatz zwischen beiden."""
        seite.page.click("#mode-compare")
        seite.page.wait_for_timeout(300)
        seite.datei_waehlen("fullband", "A")
        seite.page.wait_for_timeout(1500)
        seite.datei_waehlen("lossy", "B")
        seite.warte_auf_bild()
        # Der Platzhalter ist selbst eine Karte: erst der fertige Bericht setzt
        # den Versatz und überschriebe sonst den Wert unten
        seite.page.wait_for_function(
            "() => document.querySelectorAll('#report .card').length >= 3",
            timeout=90000)
        assert seite.page.locator("#abswitch").inner_text() == "Hören: A"
        seite.page.evaluate("() => { state.versatz = 0.5; }")
        seite.page.click("#abswitch")
        assert seite.page.locator("#abswitch").inner_text() == "Hören: B"
        quelle = seite.page.evaluate("() => segmentQuelle(1.0)")
        assert "lossy" in quelle
        start = float(quelle.split("start=")[1].split("&")[0])
        t0 = seite.page.evaluate("() => state.boxes[0].t0")
        assert abs(start - max(0.0, t0 + 1.0 - 0.5)) < 1e-3
        seite.page.keyboard.press("x")
        assert seite.page.locator("#abswitch").inner_text() == "Hören: A"


class TestSpracheVomServer:
    def test_voreinstellung_ohne_parameter(self, browser, dienst):
        """Ohne ?lang= entscheidet Accept-Language - wie für die Bewertungen."""
        kontext = browser.new_context(locale="en-US", extra_http_headers={
            "Accept-Language": "en-US,en;q=0.9"})
        seite = kontext.new_page()
        try:
            seite.goto(dienst + "/", wait_until="networkidle")
            assert seite.evaluate("() => window.LANG") == "en"
            assert seite.locator("html").get_attribute("lang") == "en"
        finally:
            kontext.close()


class TestUploadFortschritt:
    def test_datei_ueber_die_oberflaeche(self, seite, fullband):
        seite.page.set_input_files("#file-input", str(fullband))
        seite.page.wait_for_function(
            "() => /1/.test(document.getElementById('upstatus').textContent)"
            " && !/%/.test(document.getElementById('upstatus').textContent)",
            timeout=60000)
        assert seite.page.evaluate("() => state.root") == "uploads"
        seite.warte_auf_bild()

    def test_dieselbe_datei_ein_zweites_mal(self, seite, fullband):
        """Ohne geleertes Eingabefeld löst der Browser kein change-Ereignis
        aus, und ein zweiter Versuch mit derselben Datei tat nichts."""
        gesendet = []
        seite.page.on("request", lambda r: gesendet.append(r.url)
                      if r.method == "POST" and "/api/upload" in r.url else None)
        for i in (1, 2):
            with seite.page.expect_response(lambda r: "/api/upload" in r.url,
                                            timeout=60000):
                seite.page.set_input_files("#file-input", str(fullband))
            assert len(gesendet) == i
            assert seite.page.input_value("#file-input") == ""
            seite.warte_auf_bild()


class TestZusammenspiel:
    """Fehler, die nur im Zusammenspiel der Oberfläche auftreten."""

    def test_voreinstellung_setzt_die_frequenzgrenzen_zurueck(self, seite):
        """Nach „Vinyl/Tape“ blieb jede andere Ansicht bei 10 bis 2000 Hz."""
        seite.page.select_option("#preset", "vinyl")
        assert seite.page.input_value("#fmax") == "2000"
        for name in ("mastering", "detail"):
            seite.page.select_option("#preset", "vinyl")
            seite.page.select_option("#preset", name)
            assert seite.page.input_value("#fmin") == ""
            assert seite.page.input_value("#fmax") == ""

    def test_reiner_frequenzzoom_nennt_die_zeitspanne(self, seite):
        seite.datei_waehlen("fullband")
        seite.warte_auf_bild()
        seite.page.evaluate("() => { state.zoom = { fmin: 1000, fmax: 5000 };"
                            " updateZoomInfo(); }")
        text = seite.page.inner_text("#zoominfo")
        assert "0:08" in text, text                  # die Datei dauert 8 s

    def test_verspaetete_ordnerliste_wird_verworfen(self, seite):
        """Antwortet der alte Ordner nach dem neuen, stand sein Inhalt unter
        dem neuen Ordner."""
        seite.page.evaluate("""() => {
            const echt = window.fetch;
            window.fetch = (url, ...rest) => String(url).includes("root=proben")
              ? new Promise((r) => setTimeout(r, 700)).then(() => echt(url, ...rest))
              : echt(url, ...rest);
            state.root = "proben"; browse("");
            state.root = "uploads"; browse("");
        }""")
        seite.page.wait_for_timeout(1500)
        namen = seite.page.locator("#listing .nm").all_inner_texts()
        assert not any("lossy" in n for n in namen), namen

    def test_alle_markieren_achtet_den_filter(self, seite):
        """Mit Filter markierte „alle“ auch die ausgeblendeten Dateien - und
        löschte sie mit."""
        seite.page.evaluate("""() => {
            state.root = "uploads";
            $("listing").innerHTML = ["eins", "zwei"].map((n) =>
              `<div class="item file" data-path="${n}.flac"><span class="nm">${n}</span></div>`
            ).join("");
            auswahl.clear(); auswahlLeiste();
        }""")
        seite.page.fill("#filter", "eins")
        seite.page.click("#up-all")
        assert seite.page.evaluate("() => [...auswahl]") == ["eins.flac"]
        seite.page.evaluate("() => auswahl.clear()")

    def test_scan_treffer_nach_ordnerwechsel(self, seite):
        """Der Treffer wurde im gerade gewählten statt im geprüften Ordner
        gesucht."""
        seite.page.click("#scan")
        seite.page.wait_for_selector("td.file:has-text('lossy')", timeout=90000)
        seite.page.select_option("#root", "uploads")
        seite.page.wait_for_timeout(300)
        seite.page.click("td.file:has-text('lossy')")
        assert seite.page.evaluate("() => state.a.root") == "proben"
        seite.warte_auf_bild()

    def test_sortierung_mit_defekter_datei(self, seite):
        """-1 als Ersatzwert lässt sich nicht mit Text vergleichen."""
        reihe = seite.page.evaluate("""() => {
            scanData = { root: "proben", files: [
              { name: "a", path: "a", codec: "wav" }, { name: "x", path: "x", error: "defekt" },
              { name: "b", path: "b", codec: "aac" }, { name: "c", path: "c", codec: "mp3" }] };
            scanSort = { key: "codec", dir: 1 };
            drawScan();
            return [...document.querySelectorAll("#scanout td.file")]
              .map((td) => decodeURIComponent(td.dataset.path));
        }""")
        assert reihe == ["x", "b", "c", "a"]

    def test_permalink_traegt_die_vergleichsoptionen(self, browser, dienst):
        s = Seite(browser, dienst)
        try:
            s.page.evaluate("""() => { $("align").checked = false;
                $("diff").checked = false; $("diff_range").value = "12"; writeHash(); }""")
            adresse = s.page.evaluate("() => location.href")
            neu = browser.new_page()
            try:
                neu.goto(adresse, wait_until="networkidle")
                assert neu.evaluate("() => [$('align').checked, $('diff').checked,"
                                    " $('diff_range').value]") == [False, False, "12"]
            finally:
                neu.close()
            assert not s.fehler, s.fehler
        finally:
            s.schliessen()

    def test_tastenkombinationen_bleiben_beim_browser(self, seite):
        """Strg+X schaltete A/B um, Enter auf einem Knopf zeichnete zusätzlich."""
        seite.datei_waehlen("fullband")
        seite.warte_auf_bild()
        seite.page.wait_for_selector("#report .card", timeout=90000)
        seite.page.evaluate("""() => { window.umgeschaltet = window.gezeichnet = 0;
            switchAB = () => { window.umgeschaltet++; };
            render = () => { window.gezeichnet++; }; document.activeElement.blur(); }""")
        seite.page.keyboard.press("Control+x")
        seite.page.keyboard.press("Control+Enter")
        assert seite.page.evaluate("() => [umgeschaltet, gezeichnet]") == [0, 0]
        seite.page.keyboard.press("x")
        seite.page.keyboard.press("Enter")
        assert seite.page.evaluate("() => [umgeschaltet, gezeichnet]") == [1, 1]
        seite.page.evaluate("""() => { window.geklickt = 0;
            const knopf = document.createElement("button");
            knopf.onclick = () => { window.geklickt++; };
            document.body.append(knopf); knopf.focus(); }""")
        seite.page.keyboard.press("Enter")
        assert seite.page.evaluate("() => [geklickt, gezeichnet]") == [1, 1]

    def test_erneutes_abspielen_beginnt_am_bildanfang(self, seite):
        """Nach A/B beginnt die Quelle mitten im Bild; am Ende angekommen,
        spielte „Abspielen“ nur noch dieses Reststück."""
        seite.datei_waehlen("fullband")
        seite.warte_auf_bild()
        quelle = seite.page.evaluate("""() => {
            abspielen = () => {};
            state.abspielBeginn = 5; audio.src = segmentQuelle(5);
            audio.dispatchEvent(new Event("ended"));
            playSegment();
            return [state.abspielBeginn, audio.src === new URL(segmentQuelle(0), location).href];
        }""")
        assert quelle == [0, True]

    @pytest.mark.parametrize("korrelation,uebernommen", [(0.1, False), (-0.98, True)])
    def test_versatz_nur_bei_gemeinsamem_ursprung(self, seite, korrelation, uebernommen):
        """Bei fremdem Material ist der gefundene Versatz Zufall."""
        versatz = seite.page.evaluate("""async (r) => {
            state.a = { root: "proben", path: "a" }; state.b = { root: "proben", path: "b" };
            state.versatz = 0; state.versatzGenau = false;
            jget = async () => ({ offset_ms: 500, offset_samples: 22050,
              correlation: r, gain_db: 0,
              residual_db: -3, residual_peak_db: 0, analysed_seconds: 1, sample_rate: 44100,
              verdict: { level: "warn", text: "x" } });
            await runNullTest();
            return [state.versatz, state.versatzGenau];
        }""", korrelation)
        assert versatz == ([0.5, True] if uebernommen else [0, False])


class TestAuswahlwechsel:
    """Was zur vorigen Auswahl gehört, darf nicht unter der neuen stehen."""

    @pytest.fixture
    def vergleich(self, seite):
        seite.page.click("#mode-compare")
        seite.page.wait_for_selector(".item .pick button")
        seite.datei_waehlen("fullband", "A")
        seite.warte_auf_bild()
        seite.datei_waehlen("lossy", "B")
        self.warte_auf_felder(seite, 3)
        seite.page.wait_for_selector("#report .card:nth-child(3)", timeout=60000)
        return seite

    @staticmethod
    def warte_auf_felder(seite, anzahl):
        seite.page.wait_for_function(
            "(n) => state.boxes.length === n && $('busy').hidden", arg=anzahl,
            timeout=60000)

    @pytest.mark.parametrize("knopf,karte,adresse,scheitert", [
        ("nulltest", "nullcard", "/api/nulltest", False),
        ("residual", "rescard", "/api/residual.json", False),
        ("clicks", "clickcard", "/api/clicks", False),
        ("nulltest", "nullcard", "/api/nulltest", True),
    ])
    def test_spaete_antwort_gilt_nicht_mehr(self, vergleich, knopf, karte, adresse,
                                            scheitert):
        """Die Karte der alten Dateien landete im neuen Bericht, ihr Versatz
        beim neuen Paar."""
        page = vergleich.page
        page.evaluate("""([adresse, scheitert]) => {
            const holen = jget;
            const tor = new Promise((ok) => { window.freigeben = ok; });
            jget = async (url) => {
                if (!url.startsWith(adresse)) return holen(url);
                const antwort = await holen(url);
                await tor;
                if (scheitert) throw new Error("zu spät");
                window.beantwortet = true;
                return antwort;
            };
        }""", [adresse, scheitert])
        page.click(f"#{knopf}")
        assert page.locator(f"#{knopf}").is_disabled()
        # A und B wechseln, damit auch die Messung an A allein hinfällig wird
        page.click("#swap")
        page.wait_for_function("() => $('busy').hidden && !state.versatzGenau")
        page.wait_for_selector("#report .card:nth-child(3)", timeout=60000)
        assert page.locator(f"#{knopf}").is_enabled()
        beschriftung = page.locator(f"#{knopf}").inner_text()
        vorher = page.evaluate("() => state.versatz")
        page.evaluate("() => freigeben()")
        page.wait_for_timeout(1000)
        assert page.locator(f"#{karte}").count() == 0
        assert page.evaluate("() => [state.versatz, state.versatzGenau]") == [vorher, False]
        assert page.locator(f"#{knopf}").inner_text() == beschriftung

    def test_moduswechsel_zeichnet_neu(self, vergleich):
        """Im Einzelmodus standen weiter drei Bildfelder, und „Bild speichern“
        lieferte den Vergleich."""
        page = vergleich.page
        page.click("#mode-single")
        self.warte_auf_felder(vergleich, 1)
        assert page.evaluate("() => $('dl').download") == "fullband.png"
        page.click("#mode-compare")
        self.warte_auf_felder(vergleich, 3)
        assert page.evaluate("() => $('dl').download") == "vergleich_fullband.png"

    def test_permalink_zeichnet_nur_einmal(self, vergleich, browser):
        vergleich.page.evaluate("() => writeHash()")
        neu = browser.new_page()
        try:
            bilder = []
            neu.on("request", lambda r: bilder.append(r.url) if ".png?" in r.url else None)
            neu.goto(vergleich.page.evaluate("() => location.href"),
                     wait_until="networkidle")
            neu.wait_for_function("() => state.boxes.length === 3", timeout=60000)
            assert len(bilder) == 1 and "/api/compare.png" in bilder[0], bilder
        finally:
            neu.close()

    def test_versatz_eines_samples_kommt_an(self, vergleich):
        """Beim Umschalten A/B ging er auf ganze Millisekunden verloren."""
        starts = vergleich.page.evaluate("""() => {
            state.hoeren = "b";
            return [0, 1 / 44100].map((versatz) => {
                state.versatz = versatz;
                return +new URL(segmentQuelle(1), location).searchParams.get("start");
            });
        }""")
        assert (starts[0] - starts[1]) * 44100 == pytest.approx(1, abs=0.05)

    def test_ladefehler_nimmt_das_fremde_bild_weg(self, seite):
        """Die neue Datei war gewählt, gespeichert wurde das Bild der alten."""
        page = seite.page
        seite.datei_waehlen("fullband")
        seite.warte_auf_bild()
        page.wait_for_selector("#report .card:nth-child(3)", timeout=60000)
        page.route("**/api/spectrogram.png?*", lambda r: r.fulfill(
            status=422, json={"detail": "Testfehler"}))

        # Dieselbe Datei, andere Darstellung: ihr Bild darf stehen bleiben
        page.click("#render")
        page.wait_for_selector("#error:not([hidden])")
        assert page.locator("#dl").is_visible()

        seite.datei_waehlen("clicks")
        page.wait_for_function("() => $('viewer').hidden && !$('error').hidden")
        assert page.evaluate("() => [state.boxes.length, $('dl').hasAttribute('href'),"
                             " $('spec').hasAttribute('src'),"
                             " $('report').childElementCount]") == [0, False, False, 0]
        page.unroute("**/api/spectrogram.png?*")
        page.click("#render")
        seite.warte_auf_bild()
        assert page.evaluate("() => $('dl').download") == "clicks.png"
        seite.fehler[:] = [f for f in seite.fehler if "422" not in f]
