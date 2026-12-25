"""Kommandozeile: sie muss dasselbe sagen wie Oberfläche und API."""

import json
import os
import shutil
import subprocess
import sys

import pytest

import spectro
from app import band, core
from app.i18n import t
from app.sidecar import SidecarStore
from conftest import SR, tone, write_pcm


def starten(monkeypatch, *argv) -> int:
    monkeypatch.setattr(sys, "argv", ["spectro.py", *map(str, argv)])
    return spectro.main()


class TestBandurteil:
    def test_cutoff_urteilt_bei_der_bezugsaufloesung(self, lossy, capsys, monkeypatch):
        """--cutoff bewertet wie der Bericht bei REFERENCE_NFFT, nicht bei der
        FFT-Größe des Bildes (Standard 2048). Die Lage einer Steilkante hängt
        vom Analysefenster ab - sonst könnten CLI und Oberfläche für dieselbe
        Datei verschiedene Urteile fällen."""
        aufloesungen = []
        original = band.band_analysis

        def mitschreiben(mag, sr, nfft, *args, **kwargs):
            aufloesungen.append(nfft)
            return original(mag, sr, nfft, *args, **kwargs)

        monkeypatch.setattr(band, "band_analysis", mitschreiben)
        monkeypatch.setattr(sys, "argv", ["spectro.py", "--cutoff", "--no-image",
                                          "--lang", "de", str(lossy)])
        assert spectro.main() == 0
        assert aufloesungen == [core.REFERENCE_NFFT]

        erwartet = core.band_report(str(lossy), core.Params(lang="de"))
        assert erwartet["verdict"]["text"] in capsys.readouterr().out

    @pytest.mark.parametrize("fft", ["2048", "8192"])
    def test_urteil_wie_im_bericht(self, lossy, capsys, monkeypatch, fft):
        monkeypatch.setattr(sys, "argv", ["spectro.py", "--cutoff", "--no-image",
                                          "--fft", fft, "--lang", "en", str(lossy)])
        assert spectro.main() == 0
        bericht = core.summary(str(lossy), core.Params(nfft=int(fft), lang="en"),
                               with_loudness=False)
        assert bericht["verdict"]["text"] in capsys.readouterr().out


@pytest.fixture
def sammlung(tmp_path, fullband, lossy, broken):
    import shutil
    ordner = tmp_path / "sammlung"
    (ordner / "b").mkdir(parents=True)
    shutil.copy(fullband, ordner / "a.flac")
    shutil.copy(lossy, ordner / "b" / "c.mp3")
    shutil.copy(broken, ordner / "b" / "d.flac")
    shutil.copy(fullband, ordner / "e.flac")
    return ordner


class TestScan:
    def test_parallel_wie_nacheinander(self, sammlung, capsys, monkeypatch):
        """Mehrere Arbeits-Threads ändern weder Ergebnis noch Reihenfolge."""
        ergebnisse = []
        for jobs in (1, 3):
            assert starten(monkeypatch, "--scan", sammlung, "--json", "--seconds", 5,
                           "-j", jobs) == 1                  # d.flac ist kaputt
            ergebnisse.append(json.loads(capsys.readouterr().out))
        einzeln, parallel = ergebnisse
        assert [f["path"] for f in parallel["files"]] == \
            ["a.flac", "b/c.mp3", "b/d.flac", "e.flac"]
        assert parallel == einzeln

    def test_unerwarteter_fehler_beendet_den_scan_nicht(self, sammlung, capsys,
                                                         monkeypatch):
        original = core.quickcheck

        def mal_so_mal_so(pfad, *args, **kwargs):
            if pfad.endswith("a.flac"):
                raise RuntimeError("ganz unerwartet")
            return original(pfad, *args, **kwargs)

        monkeypatch.setattr(core, "quickcheck", mal_so_mal_so)
        assert starten(monkeypatch, "--scan", sammlung, "--json", "--seconds", 5) == 1
        d = json.loads(capsys.readouterr().out)
        fehler = {f["path"]: f.get("error") for f in d["files"]}
        assert "ganz unerwartet" in fehler["a.flac"]
        assert fehler["e.flac"] is None

    def test_ablage_trennt_die_scan_ordner(self, tmp_path, sammlung, fullband, capsys,
                                           monkeypatch):
        """Früher landeten alle Ordner unter demselben Schlüssel "cli"."""
        import shutil
        zweiter = tmp_path / "zweiter"
        zweiter.mkdir()
        shutil.copy(fullband, zweiter / "a.flac")
        index = tmp_path / "index"
        for ordner in (sammlung, zweiter):
            starten(monkeypatch, "--scan", ordner, "--index", index, "--seconds", 5, "-q")
        wurzeln = {json.loads(f.read_text())["root"] for f in index.rglob("*.json")}
        assert wurzeln == {str(sammlung), str(zweiter)}
        capsys.readouterr()


class TestBildnamen:
    def test_gleichnamige_dateien_ueberschreiben_sich_nicht(self):
        """CD1/01.flac, CD2/01.flac, CD3/01.flac: vorher landete das dritte
        Bild auf dem Namen des zweiten."""
        geschrieben: set = set()
        for ordner in ("CD1", "CD2", "CD3", "CD4"):
            name = spectro.unique_out("out", f"{ordner}/01.flac", geschrieben)
            assert name not in geschrieben
            geschrieben.add(name)
        assert len(geschrieben) == 4


class TestUploads:
    def test_meldung_zaehlt_nur_geloeschte(self, tmp_path, capsys, monkeypatch):
        """Schlug eine Loeschung fehl, stand sie trotzdem in der Erfolgszahl."""
        from pathlib import Path
        for name in ("a.flac", "b.flac"):
            (tmp_path / name).write_bytes(b"x" * 10)
        original = Path.unlink

        def unlink(self, *args, **kwargs):
            if self.name == "b.flac":
                raise PermissionError("gesperrt")
            return original(self, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", unlink)
        rc = starten(monkeypatch, "--upload-dir", tmp_path, "--delete-all",
                     "--yes", "--lang", "en")
        out = capsys.readouterr()
        assert rc == 1
        assert "1 upload(s) deleted" in out.out
        assert "gesperrt" in out.err
        assert not (tmp_path / "a.flac").exists() and (tmp_path / "b.flac").exists()


class TestAufraeumen:
    def test_prune_entfernt_geloeschte_und_alte_eintraege(self, tmp_path, sammlung,
                                                           fullband, capsys, monkeypatch):
        index = tmp_path / "index"
        starten(monkeypatch, "--scan", sammlung, "--index", index, "--seconds", 5, "-q")
        ablage = SidecarStore(index)
        ablage.save("cli", "alt.flac", fullband, "q", {"n": 1})      # frühere Fassung
        ablage.save("musik", "web.flac", fullband, "q", {"n": 1})    # Weboberfläche
        (sammlung / "e.flac").unlink()
        assert starten(monkeypatch, "--prune", "--index", index, "--lang", "en") == 0
        ausgabe = capsys.readouterr().out
        # a.flac und b/c.mp3 bleiben, e.flac und "cli" fallen weg, "musik" gehört
        # der Oberfläche und bleibt; b/d.flac ist kaputt und nie abgelegt worden
        assert "2 removed, 3 kept" in ausgabe
        assert ablage.load("musik", "web.flac", fullband, "q") == {"n": 1}

    def test_prune_ohne_index(self, monkeypatch):
        with pytest.raises(SystemExit):
            starten(monkeypatch, "--prune")


class TestSprache:
    def test_hilfe_auf_englisch(self, capsys, monkeypatch):
        with pytest.raises(SystemExit):
            starten(monkeypatch, "--lang", "en", "--help")
        hilfe = capsys.readouterr().out
        assert "frequency axis" in hilfe and "Frequenzachse" not in hilfe

    def test_voreinstellung_aus_der_umgebung(self, capsys, monkeypatch):
        monkeypatch.setenv("LANG_DEFAULT", "en")
        with pytest.raises(SystemExit):
            starten(monkeypatch, "--help")
        assert "frequency axis" in capsys.readouterr().out

    def test_vergleich_ohne_deutsche_reste(self, tmp_path, fullband, lossy, capsys,
                                           monkeypatch):
        assert starten(monkeypatch, "--compare", fullband, lossy, "--lang", "en",
                       "-d", tmp_path, "--null") == 0
        ausgabe = capsys.readouterr().out
        for deutsch in ("Differenz", "Nullprobe", "Versatz", "Bandkante"):
            assert deutsch not in ausgabe, ausgabe
        assert "difference: median" in ausgabe
        assert (tmp_path / "comparison.png").exists()

    def test_fehlermeldung_folgt_der_sprache(self, capsys, monkeypatch):
        with pytest.raises(SystemExit) as ende:
            starten(monkeypatch, "--fft", 1000, "--lang", "en", "x.flac")
        assert "power of two" in str(ende.value)


class TestVergleichsbild:
    def test_zielordner_wird_angelegt(self, tmp_path, fullband, lossy, monkeypatch):
        ziel = tmp_path / "neu" / "tief"
        assert starten(monkeypatch, "--compare", fullband, lossy, "--lang", "en",
                       "-d", ziel) == 0
        assert (ziel / "comparison.png").exists()

    def test_ohne_bild(self, tmp_path, fullband, lossy, capsys, monkeypatch):
        """--no-image galt beim Vergleich nicht."""
        assert starten(monkeypatch, "--compare", fullband, lossy, "--lang", "en",
                       "-d", tmp_path, "--no-image") == 0
        assert list(tmp_path.iterdir()) == []
        assert "comparison.png" not in capsys.readouterr().out


class TestMehrereMessungen:
    def test_ein_zielname_fuer_mehrere_dateien(self, tmp_path, fullband, lossy,
                                               monkeypatch):
        """Jede Datei überschrieb das Bild der vorigen."""
        ziel = tmp_path / "bild.png"
        with pytest.raises(SystemExit) as ende:
            starten(monkeypatch, "-o", ziel, fullband, lossy)
        assert "-d/--outdir" in str(ende.value)
        assert not ziel.exists()

    def test_fehler_einer_messung_laesst_die_uebrigen_laufen(self, media, capsys,
                                                             monkeypatch):
        """Zu kurz für Tiefton: --clicks lief danach gar nicht mehr."""
        kurz = write_pcm(media / "eine_sekunde.flac", tone(SR, 440), SR)
        with pytest.raises(core.AudioError) as tiefton:
            core.lowfreq_scan(str(kurz))
        anzahl = core.impulse_scan(str(kurz))["count"]
        assert starten(monkeypatch, "--no-image", "--lowfreq", "--clicks",
                       "--lang", "de", kurz) == 0
        zeilen = capsys.readouterr().out
        assert str(tiefton.value) in zeilen
        assert t("cli.impulses", "de", count=anzahl, rate=0.0, strong=0) in zeilen

    def test_json_enthaelt_die_angeforderten_messungen(self, clicks, capsys,
                                                       monkeypatch):
        """--clicks, --wow und --sweep wurden mit --json übergangen."""
        assert starten(monkeypatch, "--json", clicks) == 0
        ohne = json.loads(capsys.readouterr().out)
        assert starten(monkeypatch, "--json", "--clicks", "--wow", "--sweep",
                       clicks) == 0
        mit = json.loads(capsys.readouterr().out)
        bericht, voll = (d[0] if isinstance(d, list) else d for d in (ohne, mit))
        assert not {"clicks", "wowflutter", "sweep"} & bericht.keys()
        assert voll["clicks"]["count"] == core.impulse_scan(str(clicks))["count"]
        assert voll["wowflutter"] and voll["sweep"]
        assert {k: voll[k] for k in bericht} == bericht


class TestUngewoehnlicheNamen:
    @pytest.mark.skipif(sys.platform != "linux", reason="Dateinamen als Bytes")
    def test_latin1_im_scan(self, tmp_path, fullband):
        """Ein Name, der kein UTF-8 ist, beendete den ganzen Scan."""
        ordner = tmp_path / "alt"
        ordner.mkdir()
        shutil.copy(fullband, os.fsencode(ordner) + b"/M\xfcller.flac")
        shutil.copy(fullband, ordner / "z.flac")
        cp = subprocess.run(
            [sys.executable, spectro.__file__, "--scan", str(ordner), "--seconds", "5",
             "--index", str(tmp_path / "index"), "--csv", str(tmp_path / "s.csv")],
            capture_output=True)
        assert cp.returncode == 0, cp.stderr.decode(errors="replace")[-500:]
        tabelle = (tmp_path / "s.csv").read_bytes()
        assert b"M\xfcller.flac" in tabelle and b"z.flac" in tabelle


class TestRueckfrage:
    def test_ohne_eingabe_wird_nichts_geloescht(self, tmp_path, fullband, monkeypatch):
        """Unter cron gibt es niemanden, der antwortet."""
        shutil.copy(fullband, tmp_path / "a.flac")

        def ende(_):
            raise EOFError
        monkeypatch.setattr("builtins.input", ende)
        assert starten(monkeypatch, "--upload-dir", tmp_path, "--delete-all") == 0
        assert (tmp_path / "a.flac").exists()
