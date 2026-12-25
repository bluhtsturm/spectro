"""Vergleich zweier Dateien, Nullprobe und Residual."""

import json
import os

import numpy as np
import pytest

from app import core, render
from conftest import SR, ff, noise, tone, write_pcm


class TestVergleich:
    def test_gleiche_zeitaufloesung_bei_ungleicher_laenge(self, fullband, longer):
        """Das Spalten-Pooling arbeitet in Zweierpotenzen.

        Unterschiedlich lange Dateien bekommen dadurch verschiedene Zeitraster;
        ohne Angleichung verglich das Differenzbild verschiedene Zeitpunkte
        miteinander.
        """
        panels, _ = core.compare(str(fullband), str(longer), core.Params())
        a, b = panels[0], panels[1]
        da = (a.t1 - a.t0) / a.db.shape[1]
        db = (b.t1 - b.t0) / b.db.shape[1]
        # Rundung auf ganze Spalten laesst einen Rest von unter einem Prozent;
        # ein falsches Raster waere um den Faktor zwei daneben
        assert abs(da - db) / max(da, db) < 5e-3

    def test_versatz_wird_ausgeglichen(self, fullband, delayed):
        _, stats = core.compare(str(fullband), str(delayed), core.Params())
        assert abs(stats["offset_s"] + 0.25) < 0.05, stats["offset_s"]

    def test_zeitachse_nach_dem_ausrichten(self, fullband, delayed):
        """Die vorn beschnittene Fassung beginnt um den Versatz spaeter.

        Vorher behielt sie ihre alte Startzeit, der Rest wurde ueber die volle
        Dauer gestreckt - Achse, Zoom und A/B-Hoeren lagen daneben.
        """
        panels, stats = core.compare(str(fullband), str(delayed), core.Params())
        a, b, diff = panels
        assert stats["offset_s"] < 0                 # B beginnt spaeter
        assert a.t0 == 0.0
        assert b.t0 == pytest.approx(-stats["offset_s"], abs=1e-4)   # gerundet
        spalte_a = (a.t1 - a.t0) / a.db.shape[1]
        spalte_b = (b.t1 - b.t0) / b.db.shape[1]
        assert abs(spalte_a - spalte_b) / spalte_a < 5e-3
        assert diff.t0 == a.t0

    def test_differenz_folgt_dem_zoom(self, fullband):
        """Im Ausschnitt begann das Differenzbild bei 0 s statt beim Start."""
        p = core.Params(start=2.0, duration=4.0)
        panels, _ = core.compare(str(fullband), str(fullband), p)
        a, _, diff = panels
        assert a.t0 == pytest.approx(2.0)
        assert diff.kind == "diff"
        assert diff.t0 == pytest.approx(2.0)
        assert diff.t1 == pytest.approx(a.t1, abs=0.05)

    def test_identische_dateien_ergeben_null_differenz(self, fullband):
        _, stats = core.compare(str(fullband), str(fullband), core.Params())
        assert stats["diff"]["p90_abs_db"] == 0.0

    def test_kanalmodus_alle_wird_zur_summe(self, fullband, longer):
        """Ein Differenzbild über mehrere Kanäle ist nicht definiert."""
        panels, _ = core.compare(str(fullband), str(longer),
                                 core.Params(channels="all"))
        assert len(panels) == 3
        assert "Mono" in panels[0].label or "Summe" in panels[0].label

    def test_ausrichtung_greift_nicht_bei_fremdem_material(self, fullband, unrelated):
        """Lieber kein Versatz als ein zufälliger: bei unverwandtem Material
        darf die Suche nicht irgendeine Verschiebung erfinden."""
        _, stats = core.compare(str(fullband), str(unrelated), core.Params())
        assert stats["offset_s"] == 0.0


class TestZeitraster:
    """Der Spaltenabstand wurde aus Dauer/Spaltenzahl geschätzt. Bei
    verschieden langen Dateien kam für jede etwas anderes heraus, und ein
    identischer Anfang zeigte Unterschiede bis 38 dB."""

    @pytest.fixture(scope="class")
    def paar(self, tmp_path_factory):
        ort = tmp_path_factory.mktemp("raster")
        # Rauschen mit unregelmaessig wechselndem Pegel, alle 0,1 s neu
        pegel = np.random.default_rng(9).uniform(0.1, 1, 240)
        x = noise(SR * 24, seed=8) * np.repeat(pegel, SR // 10)
        kurz = write_pcm(ort / "kurz.flac", x[:SR * 7 + 123], SR)
        x[SR * 12:] *= 4                      # hinter dem Ende von „kurz“ lauter
        return str(kurz), str(write_pcm(ort / "lang.flac", x, SR))

    @pytest.mark.parametrize("spalten", [4000, 200])
    def test_identischer_anfang_zeigt_keine_differenz(self, paar, spalten):
        for a, b in (paar, paar[::-1]):
            panels, stats = core.compare(a, b, core.Params(max_cols=spalten))
            assert stats["offset_s"] == 0
            assert np.abs(panels[-1].db).max() < 0.01, stats["diff"]
            assert panels[-1].t1 == pytest.approx(7, abs=0.35)

    def test_versatz_folgt_dem_raster(self, paar, tmp_path):
        """Ein Versatz von 100 Spalten sind genau 100 Vorschübe. Die laute
        Stelle liegt nur in einer der Dateien; ihretwegen wurde ein beliebiger
        kleiner Versatz gemeldet."""
        x = core._decode_mono(paar[1], SR)
        spaeter = write_pcm(tmp_path / "s.flac", x[512 * 100:SR * 11], SR)
        _, stats = core.compare(paar[1], str(spaeter), core.Params())
        assert stats["offset_s"] == round(100 * 512 / SR, 4)
        assert stats["diff"]["max_abs_db"] < 0.1


class TestDifferenzbild:
    def test_beide_vorzeichen_bleiben_sichtbar(self):
        """Deckt eine Bildzeile mehrere Bins ab, zählte das Maximum – jede
        schmale Stelle, an der A leiser ist, verschwand."""
        db = np.zeros((4097, 3), dtype=np.float32)
        db[1000] = [24, -24, 0]
        db[1001] = [0, 0, 3]
        freqs = np.linspace(0, SR / 2, 550)
        diff = render.remap(db, SR, 8192, freqs, vorzeichen=True)
        assert diff[:, 0].max() == 24 and diff[:, 0].min() == 0
        np.testing.assert_array_equal(diff[:, 1], -diff[:, 0])
        assert diff[:, 2].max() == 3
        assert render.remap(db, SR, 8192, freqs)[:, 1].min() == 0     # Pegelbild: Maximum


class TestNullprobe:
    def test_identisch(self, fullband):
        r = core.null_test(str(fullband), str(fullband))
        assert r["residual_db"] < -100
        assert r["correlation"] > 0.999
        assert r["verdict"]["level"] == "ok"

    def test_fremdes_material_wird_erkannt(self, fullband, unrelated):
        r = core.null_test(str(fullband), str(unrelated))
        assert r["correlation"] < 0.5
        assert "Ursprung" in r["verdict"]["text"]

    def test_versatz_wird_gefunden(self, fullband, delayed):
        r = core.null_test(str(fullband), str(delayed))
        assert abs(r["offset_ms"] + 250) < 5
        assert r["residual_db"] < -40

    def test_stille_wird_abgewiesen(self, fullband, silence):
        with pytest.raises(core.AudioError, match="still"):
            core.null_test(str(fullband), str(silence))

    def test_vertauschte_kanaele_sind_nicht_identisch(self, tmp_path):
        """Verglichen wurde die Monosumme, und die ist bei vertauschten Kanälen
        gleich: −214 dB, „bitgenau“. Das Residual derselben Dateien war so laut
        wie die Aufnahme."""
        l, r = noise(2 * SR), noise(2 * SR, 2)
        a, b = (str(write_pcm(tmp_path / f"{n}.flac", np.c_[x, y], SR, 2))
                for n, x, y in (("lr", l, r), ("rl", r, l)))
        null = core.null_test(a, b)
        rest = core.null_residual(a, b, str(tmp_path / "rest.flac"))
        assert null["residual_db"] == rest["residual_db"] > -10
        assert null["offset_samples"] == rest["offset_samples"] == 0
        assert null["verdict"]["level"] == "warn"

    def test_gegenphasiges_stereo(self, tmp_path):
        """R = −L: die Summe ist null, darin findet sich kein Versatz."""
        x = noise(2 * SR)
        a = str(write_pcm(tmp_path / "a.flac", np.c_[x, -x], SR, 2))
        b = str(write_pcm(tmp_path / "b.flac", np.c_[x, -x][1000:], SR, 2))
        for r in (core.null_test(a, b),
                  core.null_residual(a, b, str(tmp_path / "rest.flac"))):
            assert r["offset_samples"] == 1000 and r["residual_db"] < -90
        json.dumps(core.null_test(a, b))               # keine numpy-Typen

    @pytest.mark.parametrize("schnitt", [0, 4 * 8000])
    def test_stille_mitte(self, tmp_path, schnitt):
        """Gesucht wird der Versatz in 30 s aus der Mitte. War sie still, kamen
        −30 s Versatz und Korrelation 0 heraus."""
        sr = 8000
        x = np.concatenate((noise(sr), np.zeros(32 * sr), noise(sr, seed=2)))
        a = str(write_pcm(tmp_path / "a.flac", x, sr))
        b = str(write_pcm(tmp_path / "b.flac", x[:x.size - schnitt], sr))
        r = core.null_test(a, b)
        assert r["offset_samples"] == 0 and r["residual_db"] < -90
        assert r["verdict"]["level"] == "ok"


class TestResidual:
    def test_entknacksen_hinterlaesst_impulse(self, tmp_path, clicks, declicked):
        out = tmp_path / "residual.flac"
        r = core.null_residual(str(clicks), str(declicked), str(out))
        assert out.exists()
        # Das Entfernte ist impulsartig: deutlich höherer Crest als die Quelle
        assert r["crest_db"] - r["source_crest_db"] > 10
        assert r["verdict"]["level"] == "ok"
        # Und die Energie sitzt an den Stellen, an denen die Knackser waren.
        # Nicht mit impulse_scan pruefen: der Entknackser ersetzt ein Fenster
        # von etwa 55 ms, das Residual besteht also aus breiten Bursts.
        from conftest import CLICK_TIMES
        x = core._decode_mono(str(out), 44100)
        blocke = 4410                                   # 100 ms
        e = (x[:len(x) // blocke * blocke].reshape(-1, blocke) ** 2).mean(axis=1)
        ruhe = float(np.median(e))
        # An den Knackser-Stellen liegt die Energie rund 13 dB über dem
        # ruhigen Rest; der Faktor 10 lässt dafür etwas Luft.
        laut = [t for t in CLICK_TIMES if e[int(t * 44100 / blocke)] > ruhe * 10]
        assert len(laut) == len(CLICK_TIMES), (laut, ruhe)

    def test_kennzahlen_der_zerlegung_vorhanden(self, tmp_path, clicks, declicked):
        out = tmp_path / "r2.flac"
        r = core.null_residual(str(clicks), str(declicked), str(out))
        for feld in ("quiet_rel_db", "loud_rel_db", "shape_correlation"):
            assert feld in r, feld

    def test_reine_pegelaenderung_bleibt_uebrig_klein(self, tmp_path, media, fullband):
        """Ein konstanter Pegelunterschied wird abgeglichen, nicht gemeldet."""
        from conftest import ff
        leiser = media / "leiser.flac"
        if not leiser.exists():
            ff(["-i", str(fullband), "-af", "volume=-6dB", str(leiser)])
        out = tmp_path / "r3.flac"
        r = core.null_residual(str(fullband), str(leiser), str(out))
        assert r["residual_db"] < -60
        assert abs(r["gain_db"] - 6.0) < 0.5

    def test_verstuemmeltes_material_wird_abgewiesen(self, tmp_path, fullband, broken):
        with pytest.raises(core.AudioError):
            core.null_residual(str(fullband), str(broken), str(tmp_path / "x.flac"))

    def test_stereo_mit_versatz_und_pegel(self, tmp_path, stereo_paar):
        a, b = stereo_paar
        out = tmp_path / "st.flac"
        r = core.null_residual(str(a), str(b), str(out))
        assert r["channels"] == 2
        assert abs(r["offset_ms"] + 20) < 0.1
        assert abs(r["gain_db"] - 3.0) < 0.1
        assert r["residual_db"] < -60
        assert core.probe(str(out))["channels"] == 2

    def test_speicher_bleibt_im_rahmen(self, tmp_path, stereo_paar):
        """Beide Fassungen einmal als float32, alles Weitere blockweise.

        Dazu kommt ein fester Anteil fuer die Kreuzkorrelation ueber hoechstens
        30 s, unabhaengig von der Laenge. Vorher lagen beide Dateien, ihre
        Summen und das Residual gleichzeitig in doppelter Genauigkeit vor: fuer
        diese Minute 303 MB statt 137 MB, fuer fuenf Minuten in 96 kHz 3,1 GB.
        """
        import tracemalloc
        a, b = stereo_paar
        signal = 2 * 60 * 44100 * 2 * 4               # beide Dateien, float32
        tracemalloc.start()
        try:
            core.null_residual(str(a), str(b), str(tmp_path / "m.flac"))
            spitze = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert spitze < signal + 128 * 2**20, (spitze / 2**20, signal / 2**20)

    def test_residual_wird_erst_fertig_sichtbar(self, tmp_path, clicks, declicked):
        """Keine Zwischendatei bleibt liegen, und nur die fertige Datei traegt
        den endgueltigen Namen."""
        out = tmp_path / "fertig.flac"
        core.null_residual(str(clicks), str(declicked), str(out))
        assert [f.name for f in tmp_path.iterdir()] == ["fertig.flac"]

    def test_abbruch_laesst_die_alte_datei_stehen(self, tmp_path):
        """Bricht das Schreiben ab, bleibt ein vorhandenes Ergebnis unberührt
        und es liegt keine halbe Datei herum."""
        from app import compare
        out = tmp_path / "residual.flac"
        out.write_bytes(b"altes Ergebnis")

        def bloecke():
            yield np.zeros(44100, dtype=np.float32).tobytes()
            raise RuntimeError("Abbruch mitten im Schreiben")

        with pytest.raises(RuntimeError):
            compare._write_flac(str(out), 44100, 1, bloecke())
        assert out.read_bytes() == b"altes Ergebnis"
        assert [f.name for f in tmp_path.iterdir()] == ["residual.flac"]


class TestFrequenzachse:
    """Wie FFT-Bins auf Bildzeilen abgebildet werden."""

    SR, NFFT, ZEILEN = 44100, 16384, 550

    def _alt(self, db, freqs, nfft):
        """Die fruehere Abbildung: reine lineare Interpolation."""
        df = self.SR / nfft
        idx = np.clip(freqs / df, 0, db.shape[0] - 1.000001)
        i0 = idx.astype(int)
        frac = (idx - i0)[:, None].astype(np.float32)
        return db[i0] * (1 - frac) + db[i0 + 1] * frac

    def test_schmaler_ton_verschwindet_nie(self):
        """Bei 15 Bins je Zeile fiel ein Ton fast immer zwischen zwei
        Stichproben durch - jetzt zählt der lauteste Bin der Zeile."""
        bins = self.NFFT // 2 + 1
        freqs = core.target_freqs("linear", 0, self.SR / 2, self.ZEILEN)
        verschwunden = 0
        for j in range(50, bins - 50, 41):
            db = np.full((bins, 2), -100.0, dtype=np.float32)
            db[j] = 0.0
            verschwunden += core.remap(db, self.SR, self.NFFT, freqs).max() < -1
        assert verschwunden == 0

    @pytest.mark.parametrize("scale", ["linear", "log", "mel"])
    def test_schmale_zeilen_bleiben_interpoliert(self, scale):
        """Wo eine Zeile weniger als zwei Bins abdeckt, ändert sich nichts -
        die Standardansicht (FFT 2048, linear) sieht aus wie vorher."""
        nfft = 2048
        bins = nfft // 2 + 1
        db = np.random.default_rng(3).normal(-60, 10, (bins, 4)).astype(np.float32)
        freqs = core.target_freqs(scale, 0, self.SR / 2, self.ZEILEN)
        idx = freqs / (self.SR / nfft)
        breite = np.diff(np.concatenate(([idx[0]], (idx[:-1] + idx[1:]) / 2, [idx[-1]])))
        schmal = breite < 2
        erwartet = self._alt(db, freqs, nfft)
        neu = core.remap(db, self.SR, nfft, freqs)
        np.testing.assert_array_equal(neu[schmal], erwartet[schmal])
        if scale == "linear":
            assert schmal.all()

    def test_breite_zeile_zeigt_ihr_maximum(self):
        db = np.random.default_rng(4).normal(-60, 10, (self.NFFT // 2 + 1, 3))
        db = db.astype(np.float32)
        freqs = core.target_freqs("linear", 0, self.SR / 2, self.ZEILEN)
        neu = core.remap(db, self.SR, self.NFFT, freqs)
        df = self.SR / self.NFFT
        k = 300                                   # eine Zeile mitten im Bild
        idx = freqs / df
        lo = int(np.ceil((idx[k - 1] + idx[k]) / 2))
        hi = int(np.ceil((idx[k] + idx[k + 1]) / 2))
        np.testing.assert_array_equal(neu[k], db[lo:hi].max(axis=0))


class TestRobustheit:
    def test_defekte_datei_endet_als_audioerror(self, broken):
        with pytest.raises(core.AudioError):
            core.analyse(str(broken), core.Params())

    def test_datei_kuerzer_als_das_fenster(self, media):
        from conftest import write_pcm, tone, SR
        p = media / "sehr_kurz.wav"
        write_pcm(p.with_suffix(".flac"), tone(2000, 1000), SR)
        a = core.analyse(str(p.with_suffix(".flac")), core.Params(nfft=8192))
        assert a.mags[0].shape[1] >= 1

    def test_render_liefert_geometrie(self, tmp_path, fullband):
        p = core.Params()
        a = core.analyse(str(fullband), p)
        boxes = core.render(core.build_panels(a, p), p, str(tmp_path / "x.png"),
                            title="t", subtitle="s")
        assert len(boxes) == 1
        b = boxes[0]
        assert 0 < b["x0"] < b["x1"] < 1
        assert 0 < b["y0"] < b["y1"] < 1
        assert b["t0"] == 0 and b["t1"] > 7

    def test_render_ohne_achsen(self, tmp_path, fullband):
        p = core.Params(raw=True)
        a = core.analyse(str(fullband), p)
        out = tmp_path / "raw.png"
        core.render(core.build_panels(a, p), p, str(out))
        assert out.stat().st_size > 1000

    @pytest.mark.parametrize("kw", [
        {"fmin": 30000},                              # ueber Nyquist (22,05 kHz)
        {"scale": "log", "fmax": 15},                 # unter dem Beginn der log-Achse
    ])
    def test_leerer_frequenzbereich_wird_abgewiesen(self, tmp_path, fullband, kw):
        """Statt eines Bildes mit rueckwaerts laufender Achse eine Meldung."""
        p = core.Params(**kw)
        a = core.analyse(str(fullband), p)
        with pytest.raises(core.AudioError, match="Frequenzbereich"):
            core.render(core.build_panels(a, p), p, str(tmp_path / "x.png"))

    def test_zeitfenster_ausserhalb_der_datei(self, fullband):
        with pytest.raises(core.AudioError):
            core.analyse(str(fullband), core.Params(start=600, duration=5))

    def test_langlauf_bleibt_im_spaltenlimit(self, longer):
        p = core.Params(max_cols=500)
        a = core.analyse(str(longer), p)
        assert a.mags[0].shape[1] <= 1000        # Pooling verdoppelt maximal
        assert abs(a.duration - 200) < 1

    def test_vergleich_mit_sehr_kurzer_datei(self, media, fullband):
        """Eine Fassung mit nur einer Spalte endete in einem IndexError."""
        kurz = write_pcm(media / "kurz_vergleich.flac", tone(1500, 1000), SR)
        for a, b in ((kurz, fullband), (fullband, kurz)):
            panels, stats = core.compare(str(a), str(b), core.Params())
            assert len(panels) == 3
            assert np.isfinite(stats["diff"]["p90_abs_db"])

    @pytest.mark.parametrize("name", ["Ke$ha - Ti$$e.flac", "x$_{^$y.flac",
                                      "M\udcfcller.flac"])
    def test_dateiname_als_beschriftung(self, tmp_path, fullband, name):
        """Zwei Dollarzeichen galten als Formel, Latin-1 brach den Satz ab."""
        p = core.Params(nfft=1024)
        a = core.analyse(str(fullband), p)
        panels = core.build_panels(a, p)
        panels[0].label = name
        ziel = tmp_path / "x.png"
        assert core.render(panels, p, str(ziel), title=name)
        assert ziel.stat().st_size > 1000


class TestAchsen:
    def test_kein_strich_ueber_dem_achsenende(self):
        """Bei fmax 19600 stand am oberen Rand „20k“."""
        assert max(render.pick_ticks("linear", 0, 19600)) <= 19600

    @pytest.mark.parametrize("scale", ["linear", "log", "mel"])
    @pytest.mark.parametrize("lo,hi", [(3100, 3900), (100, 160), (20, 22050),
                                       (0, 384000)])
    def test_jeder_ausschnitt_ist_beschriftet(self, scale, lo, hi):
        """Im Zoom lag oft keine der festen Marken im Bild."""
        striche = render.pick_ticks(scale, lo, hi)
        assert 3 <= len(striche) <= 18, striche
        assert all(lo <= f <= hi for f in striche)
        assert striche == sorted(set(striche))

    @pytest.mark.parametrize("wert,spanne,erwartet", [
        (59.9999999, 100, "1:00"), (59.99999, 10, "1:00.0"),
        (119.9999, 1, "2:00.000"), (3599.9999999, None, "1:00:00"),
        (75.0, 100, "1:15"), (75.25, 1, "1:15.250"),
    ])
    def test_zeit_wird_vor_dem_zerlegen_gerundet(self, wert, spanne, erwartet):
        assert render._fmt_time(wert, spanne) == erwartet


class TestVerpolung:
    def test_verpolte_kopie_ist_dasselbe_material(self, media, fullband):
        """Sie korreliert mit −1 und galt als „kein gemeinsamer Ursprung“."""
        p = media / "verpolt.flac"
        ff(["-i", str(fullband), "-af", "volume=-1", str(p)])
        r = core.null_test(str(fullband), str(p))
        assert r["inverted"] is True
        assert r["correlation"] < -0.99
        assert r["residual_db"] < -60
        assert r["verdict"]["level"] == "ok"
        assert "verpolt" in r["verdict"]["text"]

    def test_gleiche_polaritaet_wird_nicht_bemerkt(self, fullband, unrelated):
        for b in (fullband, unrelated):
            r = core.null_test(str(fullband), str(b))
            assert r["inverted"] is False
            assert "verpolt" not in r["verdict"]["text"]


class TestUrteilImVergleich:
    def test_haengt_nicht_an_der_anderen_datei(self, media, longer):
        """Bewertet wurde das auf das gemeinsame Zeitraster umgerechnete
        Spektrum, damit hing das Urteil an der Länge der anderen Datei."""
        x = noise(SR * 20, seed=4) * 2
        s = slice(SR * 3, SR * 9)                    # sechs Sekunden dumpf
        spektrum = np.fft.rfft(x[s])
        spektrum[np.fft.rfftfreq(SR * 6, 1 / SR) > 15000] *= 1e-4
        x[s] = np.fft.irfft(spektrum)
        kurz = write_pcm(media / "teils_dumpf_kurz.flac", x, SR)
        p = core.Params(nfft=core.REFERENCE_NFFT, overlap=0.5)
        allein = core.band_report(str(kurz), p)
        assert allein["blocks_with_edge"] > 0
        _, stats = core.compare(str(kurz), str(longer), p, align=False)
        assert stats["a"]["band"] == allein


class TestResidualRechte:
    @pytest.mark.skipif(os.name != "posix", reason="nur mit Unix-Rechten")
    def test_datei_folgt_der_umask(self, tmp_path, clicks, declicked):
        """mkstemp legt mit 0600 an, das Residual war nur für den Dienst lesbar."""
        ziel = tmp_path / "r.flac"
        alt = os.umask(0o022)
        try:
            core.null_residual(str(clicks), str(declicked), str(ziel))
        finally:
            os.umask(alt)
        assert ziel.stat().st_mode & 0o777 == 0o644
        assert [f.name for f in tmp_path.iterdir()] == ["r.flac"]
