"""Störungssuche, Tiefton und die Messwerte aus ffmpeg."""

import numpy as np
import pytest

from app import core
from conftest import CLICK_TIMES, SR, noise, tone, write_pcm


class TestStoerungssuche:
    def test_findet_die_eingesetzten_impulse(self, clicks):
        r = core.impulse_scan(str(clicks))
        gefunden = sorted(e["t"] for e in r["events"])
        for soll in CLICK_TIMES:
            assert any(abs(t - soll) < 0.05 for t in gefunden), \
                f"Impuls bei {soll}s nicht gefunden: {gefunden}"

    def test_meldet_keine_geisterimpulse(self, clicks):
        """Höchstens ein Fehltreffer je gesetztem Impuls.

        Auf digitalem Material lag die Rate bei etwa einem Fehltreffer je
        Minute; das ist die Grenze, die hier nicht überschritten werden darf.
        """
        r = core.impulse_scan(str(clicks))
        assert r["count"] <= len(CLICK_TIMES) * 2

    def test_saubere_aufnahme_bleibt_still(self, fullband):
        r = core.impulse_scan(str(fullband))
        assert r["per_minute"] < 10
        assert r["verdict"]["level"] == "ok"

    def test_bass_gegenprobe_verwirft_musiktransienten(self, media):
        """Ein Basseinsatz bringt Tiefton mit und ist damit kein Knackser."""
        import numpy as np
        from conftest import write_pcm, noise, SR
        p = media / "bassdrum.flac"
        n = SR * 6
        x = noise(n, seed=31) * 0.2
        for t in (1.0, 2.0, 3.0, 4.0):
            i = int(t * SR)
            huelle = np.exp(-np.arange(SR // 4) / (SR * 0.02))
            ton = np.sin(2 * np.pi * 60 * np.arange(SR // 4) / SR)
            x[i:i + SR // 4] += (0.8 * huelle * ton).astype(np.float32)
        write_pcm(p, x, SR)
        r = core.impulse_scan(str(p))
        assert r["count"] <= 2, [e["t"] for e in r["events"]]

    def test_zu_kurzes_material_wird_abgewiesen(self, media):
        from conftest import write_pcm, noise, SR
        p = media / "winzig.flac"
        write_pcm(p, noise(200), SR)
        with pytest.raises(core.AudioError):
            core.impulse_scan(str(p))

    def test_streamend_gleich_wie_am_stueck(self, media):
        """Die blockweise Rechnung liefert exakt die Werte der Rechnung am Stück.

        Die Impulse sitzen bewusst an den Blockgrenzen der Dekodierung, dort
        würde ein Versatz der Rahmen zuerst auffallen.
        """
        from app import measure
        from conftest import write_pcm, noise, tone, SR
        p = media / "blockgrenzen.flac"
        if not p.exists():
            n = SR * 20
            x = noise(n, seed=11) * 0.2 + tone(n, 300, amp=0.15)
            grenze = core.CHUNK_BYTES // 4
            for s in (grenze - 130, 2 * grenze + 5, 3 * grenze - 1, n - 3000):
                x[s:s + 3] += np.array([0.9, -0.75, 0.55], dtype=np.float32)
            write_pcm(p, x, SR)

        nfft, hop, hf_bins, lf_bins = 256, 64, (34, 129), 5
        hf, lf, n = measure._impulse_envelopes(str(p), SR, None, None, nfft, hop,
                                               hf_bins, lf_bins)
        x = core._decode_mono(str(p), SR, max_seconds=3600.0)
        V = np.lib.stride_tricks.sliding_window_view(x, nfft)[::hop]
        S = np.abs(np.fft.rfft(V * np.hanning(nfft).astype(np.float32),
                               axis=1)).astype(np.float32) ** 2
        assert n == x.size
        np.testing.assert_array_equal(
            hf, 10 * np.log10(S[:, hf_bins[0]:hf_bins[1]].sum(axis=1) + 1e-20))
        np.testing.assert_array_equal(
            lf, 10 * np.log10(S[:, :lf_bins].sum(axis=1) + 1e-20))

        r = core.impulse_scan(str(p))
        assert r["count"] == 4, [e["t"] for e in r["events"]]

    def test_speicher_waechst_nicht_mit_der_laenge(self, media):
        """Zwei Minuten dürfen nicht mehr Speicher kosten als ein Block.

        Vorher lag die STFT der ganzen Datei auf einmal im Speicher: zehn
        Minuten in 44,1 kHz kosteten 2,5 GB, jetzt rund 30 MB.
        """
        import tracemalloc
        from conftest import ff
        p = media / "zwei_minuten.flac"
        if not p.exists():
            ff(["-f", "lavfi", "-i", "anoisesrc=d=120:c=pink:a=0.1:r=44100",
                "-c:a", "flac", str(p)])
        tracemalloc.start()
        try:
            core.impulse_scan(str(p))
            spitze = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        # das dekodierte Signal allein wären 21 MB
        assert spitze < 64 * 2**20, spitze / 2**20


class TestTiefton:
    def test_netzbrumm_wird_gefunden(self, hum):
        r = core.lowfreq_scan(str(hum))
        assert r["mains_hz"] == 50
        assert r["hum"], "kein Brumm erkannt"
        assert any(abs(h["hz"] - 50) < 2 for h in r["hum"])

    def test_sechzig_hertz_wird_von_fuenfzig_unterschieden(self, hum60):
        """Die Auflösung von 0,24 Hz ist dafür da: mit der Auflösung der
        Bildanalyse (23 Hz bei 48 kHz) lägen 50 und 60 Hz im selben Bin."""
        r = core.lowfreq_scan(str(hum60))
        assert r["mains_hz"] == 60, r["hum"]
        assert any(abs(h["hz"] - 60) < 2 for h in r["hum"])

    def test_ohne_brumm_keine_netzfrequenz(self, fullband):
        """Vorher stand dort immer ein Wert, auch ohne jeden Befund – der war
        dann geraten."""
        r = core.lowfreq_scan(str(fullband))
        assert r["hum"] == []
        assert r["mains_hz"] is None

    def test_rumpeln_wird_gemeldet(self, rumble):
        r = core.lowfreq_scan(str(rumble))
        assert r["verdict"]["level"] == "warn"
        assert r["subsonic_db"] > -55

    def test_stille_meldet_weder_brumm_noch_rumpeln(self, silence):
        """Bei einer stillen Aufnahme liegt der Tiefstton zwangsläufig nahe am
        Gesamtpegel - ohne Absolutschwelle gäbe das eine Rumpelwarnung."""
        r = core.lowfreq_scan(str(silence))
        assert r["verdict"]["level"] == "ok", r["verdict"]["text"]
        assert not r["hum"]

    def test_sauberes_material_ohne_befund(self, fullband):
        r = core.lowfreq_scan(str(fullband))
        assert r["verdict"]["level"] == "ok"


class TestMesswerte:
    def test_aufgeblasene_bittiefe_wird_erkannt(self, fake24):
        rep = core.summary(str(fake24), core.Params())
        l = rep["loudness"]
        assert l["bit_depth_effective"] == 16
        assert l["bit_depth_container"] == 24

    def test_leise_echte_24_bit_gelten_nicht_als_hochgerechnet(self, quiet24):
        """Der erste Ansatz nahm den aussteuerungsabhängigen Wert und hätte
        jede leise 24-bit-Aufnahme als hochgerechnet gemeldet."""
        rep = core.summary(str(quiet24), core.Params())
        l = rep["loudness"]
        assert l["bit_depth_effective"] == l["bit_depth_container"]

    def test_bittiefe_entfaellt_bei_verlustbehafteten_quellen(self, lossy):
        """Dort liefert der Decoder Fließkomma - der Wert beschriebe den
        Decoder, nicht die Datei."""
        rep = core.summary(str(lossy), core.Params())
        assert "bit_depth_effective" not in rep["loudness"]

    def test_lautheit_wird_gelesen(self, fullband):
        l = core.loudness(str(fullband))
        assert l["lufs_integrated"] < 0
        assert "true_peak_dbfs" in l and "peak_dbfs" in l

    def test_stereowerte_bei_mono_leer(self, fullband):
        assert core.stereo_stats(str(fullband), core.Params()) == {}


class TestUebersteuerung:
    """Die Beurteilung stützt sich auf Flat factor und Spitzenzahl.

    Der True Peak allein genügt nicht: er lag auch bei sauberen, aber lauten
    Fassungen über der Grenze (bis +2,0 dBTP), während Flat factor und
    Spitzenrate nur beim tatsächlich übersteuerten Master anschlugen.
    """

    def test_uebersteuertes_master_wird_erkannt(self, uebersteuert):
        rep = core.summary(str(uebersteuert), core.Params())
        c = rep.get("clipping")
        assert c is not None and c["level"] == "warn", rep["loudness"]
        assert c["rate_per_min"] > 30 or c["flat_factor"] > 0

    def test_sauberes_material_bleibt_unauffaellig(self, fullband):
        rep = core.summary(str(fullband), core.Params())
        c = rep.get("clipping")
        assert c is None or c["level"] != "warn" or "dBTP" in c["text"]

    def test_leise_aufnahme_ohne_befund(self, silence):
        rep = core.summary(str(silence), core.Params())
        assert rep.get("clipping") is None

    def test_bewertung_ohne_messwerte(self):
        assert core.clipping_verdict({}, 60.0) is None
        assert core.clipping_verdict({"true_peak_dbfs": -6.0}, 60.0) is None

    def test_stille_zaehlt_nicht_als_uebersteuerung(self):
        """In digitaler Stille zählt astats jedes Sample als Spitze, weil alle
        auf dem Extremwert liegen. Ohne Verankerung am Pegel gäbe das eine
        Warnung für eine leere Datei."""
        still = {"abs_peak_count": 264600, "flat_factor": 0.0, "peak_dbfs": -90.0}
        assert core.clipping_verdict(still, 6.0) is None

    def test_rate_statt_absolutzahl(self):
        """Eine lange Datei sammelt zwangsläufig mehr Spitzen – deshalb zählt
        die Rate je Minute, nicht die Gesamtzahl."""
        werte = {"abs_peak_count": 40, "flat_factor": 0.0, "peak_dbfs": -0.2}
        kurz = core.clipping_verdict(werte, 60.0)
        lang = core.clipping_verdict(werte, 3600.0)
        assert kurz is not None and kurz["level"] == "warn"
        assert lang is None


class TestDauertoene:
    def test_einstreuung_wird_gefunden(self, media):
        from conftest import write_pcm, noise, tone, SR
        p = media / "pfeifton.flac"
        n = SR * 10
        # kraeftiges Programm, dazu ein schwacher Ton bei 15 kHz - so sieht
        # eine Einstreuung aus der Aufnahmekette aus
        x = noise(n, seed=37) * 0.4 + tone(n, 1000, amp=0.35) + tone(n, 15000, amp=0.004)
        write_pcm(p, x, SR)
        a = core.analyse(str(p), core.Params(nfft=8192, overlap=0.5))
        t = core.tonal_peaks(a.mags[0], a.sr, 8192)
        assert any(abs(x["hz"] - 15000) < 60 for x in t), t

    def test_musik_erzeugt_keine_meldung(self, fullband):
        """Ein gehaltener Ton im Programm ist keine Einstreuung: er ist laut
        und breiter als eine schmalbandige Störung."""
        a = core.analyse(str(fullband), core.Params(nfft=8192, overlap=0.5))
        assert core.tonal_peaks(a.mags[0], a.sr, 8192) == []


class TestBrummAbgrenzung:
    """Musikalische Bassanteile sind kein Netzbrumm.

    An echtem Material gemessen: nachgewiesener Brumm ragte 16 bis 40 dB aus
    seinem Umfeld, während der 180-Hz-Anteil eines Popmasters und der Bass
    zweier Quelldateien bei 9,5 bis 10,1 dB lagen. Bei der früheren Schwelle
    von 8 dB meldete das Programm für ein kommerzielles Master „Netzbrumm bei
    60 Hz und Vielfachen".
    """

    def test_musik_mit_kraeftigem_bass_gilt_nicht_als_brumm(self, media):
        """Entscheidend ist das dichte Umfeld: echter Musikbass füllt das
        ganze Band, ein Netzbrumm steht allein in der Stille."""
        from conftest import SR, _saegezahn, tone, write_pcm
        p = media / "bassmusik.flac"
        if not p.exists():
            n = SR * 12
            rng = np.random.default_rng(61)
            roh = np.convolve(rng.normal(0, 1, n), np.ones(60) / 60, mode="same")
            bass = (roh / np.abs(roh).max() * 0.8).astype(np.float32)
            huelle = (0.5 + 0.5 * np.sin(2 * np.pi * 0.4 * np.arange(n) / SR))
            x = bass + (_saegezahn(n, 60.0, amp=0.05) * huelle).astype(np.float32)
            x = x + tone(n, 800, amp=0.1)
            write_pcm(p, x / max(1.0, float(np.abs(x).max())), SR)
        r = core.lowfreq_scan(str(p))
        assert not r["hum"], r["hum"]

    def test_kraeftiger_brumm_wird_weiterhin_gefunden(self, hum60):
        r = core.lowfreq_scan(str(hum60))
        assert r["mains_hz"] == 60
        assert all(h["prominence_db"] >= 14 for h in r["hum"])


class TestDynamik:
    """Ein zusammengedrücktes Master ist kein Mangel, aber eine Feststellung wert.

    Ein zweites Beispiel aus der Lautheitskrieg-Ära zeigte die Lücke: −4,9 LUFS
    bei einem Crest-Faktor von 8,6 dB, aber sauber limitiert statt übersteuert –
    Flat factor 0,0, ein einziges Sample an der Vollaussteuerung. Die
    Übersteuerungsprüfung schwieg dazu zu Recht, das Programm sagte damit aber
    gar nichts über ein offensichtlich gequetschtes Master.
    """

    def test_lautes_master_wird_festgestellt(self):
        note = core.dynamics_note({"crest_db": 8.6, "lufs_integrated": -4.9})
        assert note is not None and note["level"] == "ok"
        assert "8.6" in note["text"]

    def test_analoger_rip_bleibt_unerwaehnt(self):
        assert core.dynamics_note({"crest_db": 21.2, "lufs_integrated": -23.7}) is None

    def test_leise_aber_dichte_aufnahme_bleibt_unerwaehnt(self):
        """Ein leises Signal mit kleinem Crest ist kein lautes Master."""
        assert core.dynamics_note({"crest_db": 9.0, "lufs_integrated": -30.0}) is None

    def test_ohne_messwerte_keine_aussage(self):
        assert core.dynamics_note({}) is None
        assert core.dynamics_note({"crest_db": 8.0}) is None


class TestNiedrigeAbtastraten:
    """Das Fenster der Störungssuche dauerte unter 44,1 kHz zu lange.

    Jeder Knackser galt damit als zu breit, und der Bericht meldete „keine
    Störungen“ für eine Aufnahme voller Klicks.
    """

    @pytest.mark.parametrize("sr", [8000, 11025, 16000, 22050])
    def test_knackser_werden_gefunden(self, media, sr):
        n = sr * 8
        x = noise(n, seed=7) * 0.2 + tone(n, 300, sr=sr, amp=0.15)
        for t in CLICK_TIMES:
            i = int(t * sr)
            x[i:i + 3] += np.array([0.9, -0.75, 0.55], dtype=np.float32)
        r = core.impulse_scan(str(write_pcm(media / f"klick{sr}.flac", x, sr)))
        zeiten = [e["t"] for e in r["events"]]
        for soll in CLICK_TIMES:
            assert any(abs(t - soll) < 0.05 for t in zeiten), (soll, zeiten)

    @pytest.mark.parametrize("sr", [8000, 11025, 16000, 22050])
    def test_ohne_knackser_bleibt_es_still(self, media, sr):
        n = sr * 20
        x = noise(n, seed=8) * 0.2 + tone(n, 300, sr=sr, amp=0.15)
        r = core.impulse_scan(str(write_pcm(media / f"still{sr}.flac", x, sr)))
        assert r["per_minute"] < 10, r["count"]
        assert r["verdict"]["level"] == "ok"


class TestDauertonZwischenDenBins:
    def test_ton_an_der_rastergrenze(self, media):
        """Liegt ein Ton genau zwischen zwei Bins, springt seine Spitze.

        An einer Grenze des früheren 25-Hz-Rasters zerfiel er dadurch in zwei
        Hälften, die beide zu selten waren, um gemeldet zu werden.
        """
        df = SR / 4096
        k = next(k for k in range(1000, 1900)
                 if round(k * df / 25) != round((k + 1) * df / 25))
        hz = (k + 0.5) * df
        n = SR * 12
        x = noise(n, seed=1) * 0.2 + tone(n, 500) + tone(n, hz, amp=0.0015)
        p = write_pcm(media / "zwischen.flac", x, SR)
        a = core.analyse(str(p), core.Params(nfft=4096))
        toene = core.tonal_peaks(a.mags[0], a.sr, 4096)
        assert [abs(t["hz"] - hz) < 2 * df for t in toene] == [True], toene


class TestUebersteuerungImAusschnitt:
    def test_rate_gilt_fuer_den_ausschnitt(self, media):
        """Gezählt wird im Ausschnitt, geteilt wurde durch die ganze Dauer -
        eine übersteuerte Stelle fiel im Zoom deshalb durch das Raster."""
        n = SR * 120
        x = noise(n, seed=59) * 0.5
        stelle = noise(SR * 10, seed=5) * 6 + tone(SR * 10, 220, amp=0.9)
        x[SR * 10:SR * 20] = np.clip(stelle, -1, 1)
        p = write_pcm(media / "stellenweise.flac", x, SR)
        ausschnitt = core.summary(str(p), core.Params(start=10, duration=10))
        erwartet = ausschnitt["loudness"]["abs_peak_count"] / (10 / 60)
        assert ausschnitt["clipping"]["rate_per_min"] == pytest.approx(erwartet, rel=0.01)


class TestDekodierung:
    def test_winzige_startzeit(self, fullband):
        """Python schreibt 0,00005 als „5e-05“, und das weist ffmpeg ab."""
        p = core.Params(start=0.00005, duration=2)
        assert core.analyse(str(fullband), p).duration == pytest.approx(2, abs=0.05)
        assert core.loudness(str(fullband), 0.00005, 2)["lufs_integrated"] is not None

    def test_datei_kuerzer_als_das_fenster_zeigt_ihren_inhalt(self, media):
        """Vorher kam ein leeres Spektrum heraus - ein schwarzes Bild."""
        p = write_pcm(media / "sehr_kurz.flac", tone(1500, 1000), SR)
        a = core.analyse(str(p), core.Params(nfft=4096))
        assert a.mags[0].shape[1] == 1
        spitze = int(a.mags[0][:, 0].argmax()) * SR / 4096
        assert spitze == pytest.approx(1000, abs=2 * SR / 4096)

    def test_kanalnamen_folgen_der_reihenfolge_von_ffmpeg(self):
        """Bei 7.1 liefert ffmpeg die hinteren Kanäle vor den seitlichen."""
        assert core._channel_labels({"channel_layout": "7.1"}, 8) == \
            ["L", "R", "C", "LFE", "Lb", "Rb", "Ls", "Rs"]
        # ebenfalls acht Kanäle, aber andere
        assert "LFE" not in core._channel_labels({"channel_layout": "7.1(wide)"}, 8)


class TestLautheitImAusschnitt:
    @pytest.mark.parametrize("beginn", [None, 1.0])
    def test_audio_hinter_dem_ende_zaehlt_nicht(self, tmp_path, beginn):
        """Begrenzt war nur die Ausgabe, nicht was die Messfilter sahen: eine
        laute Stelle direkt nach dem Ausschnitt bestimmte dessen Spitze
        (−0,9 statt −46 dBFS)."""
        leise = tone(SR, 440, amp=0.005)
        davor = [tone(SR, 440, amp=0.5)] if beginn else []
        kurz = write_pcm(tmp_path / "kurz.flac", leise, SR)
        lang = write_pcm(tmp_path / "lang.flac",
                         np.concatenate([*davor, leise, leise * 180]), SR)
        soll = core.loudness(str(kurz))
        ist = core.loudness(str(lang), beginn, 1.0)
        assert ist["samples"] == SR
        for feld in ("peak_dbfs", "true_peak_dbfs", "rms_dbfs", "lufs_integrated"):
            assert ist[feld] == pytest.approx(soll[feld], abs=0.1), feld


class TestLetztesFenster:
    def test_ende_der_aufnahme_zaehlt_mit(self, tmp_path):
        """Was hinter dem letzten vollen Fenster lag, fiel weg."""
        p = core.Params()                               # Fenster 2048, Vorschub 512
        x = np.concatenate((np.zeros(2048), noise(511)))
        a = core.analyse(str(write_pcm(tmp_path / "ende.flac", x, SR)), p)
        assert a.mags[0].shape[1] == 2
        assert a.mags[0][:, 0].max() == 0 and a.mags[0][:, 1].max() > 0

    @pytest.mark.parametrize("samples,spalten", [
        (2047, 1), (2048, 1), (2049, 2), (2560, 2), (2561, 3)])
    def test_nur_bei_neuen_samples(self, tmp_path, samples, spalten):
        pfad = write_pcm(tmp_path / f"{samples}.flac", noise(samples), SR)
        assert core.analyse(str(pfad), core.Params()).mags[0].shape[1] == spalten

    def test_harter_schnitt_macht_keinen_knackser(self, tmp_path):
        """Mit Nullen aufgefüllt stünde am Ende ein Sprung, der über das ganze
        Spektrum streut – jede hart geschnittene Datei bekäme dort einen Strich."""
        pfad = write_pcm(tmp_path / "ton.flac", tone(SR + 300, 1000), SR)
        mag = core.analyse(str(pfad), core.Params()).mags[0]
        oben = 20 * np.log10(mag[200:].max(axis=0) + 1e-9)        # ab 4,3 kHz
        assert oben[-1] < np.median(oben) + 6

    def test_auch_nach_dem_verdichten(self, tmp_path):
        """Der Nachzügler kann die Verdichtung noch einmal verdoppeln; das
        gemeldete Raster muss dazu passen."""
        p = core.Params(max_cols=200)
        for n in (2048 + 512 * 398 + 1, 2048 + 512 * 399, 2048 + 512 * 399 + 1):
            a = core.analyse(str(write_pcm(tmp_path / f"{n}.flac", noise(n), SR)), p)
            fenster = 1 + -(-(n - 2048) // 512)
            assert a.mags[0].shape[1] == -(-fenster // a.pool), (n, a.pool)
