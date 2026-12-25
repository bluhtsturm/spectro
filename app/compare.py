"""Vergleich zweier Aufnahmen: Ausrichtung, Differenz, Nullprobe, Residual.

Teil des Analysekerns von spectro; core.py führt alle Module
zusammen und bleibt die Schnittstelle nach außen.
"""

from __future__ import annotations

import os
import secrets
import subprocess
import tempfile
from dataclasses import dataclass

import numpy as np

from .audio import _decoder, _decoder_error, probe
from .band import band_report, cutoff_hz, to_db
from .i18n import khz as _khz
from .i18n import t
from .params import EPS, AudioError, Params
from .stft import Analysis, analyse


def _overlap(a: np.ndarray, b: np.ndarray, lag: int):
    """Schneidet beide Spektren auf den gemeinsamen Bereich fuer Versatz `lag`."""
    if lag > 0:
        a2, b2 = a[:, lag:], b
    elif lag < 0:
        a2, b2 = a, b[:, -lag:]
    else:
        a2, b2 = a, b
    n = min(a2.shape[1], b2.shape[1])
    return a2[:, :n], b2[:, :n]


def _bandpool(x: np.ndarray, bands: int = 64) -> np.ndarray:
    """Mittelt die Frequenzbins zu wenigen Baendern - macht den Abgleich
    schnell und unempfindlich gegen Encoder-Feinheiten."""
    n = x.shape[0]
    if n <= bands:
        return x
    edges = np.linspace(0, n, bands + 1).astype(int)
    paare = zip(edges[:-1], edges[1:], strict=False)
    return np.stack([x[a:max(b, a + 1)].mean(axis=0) for a, b in paare])


def _colpool(x: np.ndarray, factor: int) -> np.ndarray:
    if factor <= 1:
        return x
    n = (x.shape[1] // factor) * factor
    if n < factor:
        return x
    return x[:, :n].reshape(x.shape[0], n // factor, factor).mean(axis=2)


def align_shift(a: np.ndarray, b: np.ndarray, max_shift_cols: int = 600) -> int:
    """Zeitversatz zwischen zwei Spektrogrammen in Spalten.

    Grob-zu-fein-Suche direkt am spektralen Abstand: erst auf stark
    reduzierten Matrizen alle Versaetze durchprobieren, dann um den besten
    Treffer herum feinjustieren. Das ist robuster als eine reine
    Huellkurven-Korrelation, die bei gleichfoermigem Material (Rauschen,
    Dauertoene, Ambient) gern danebenliegt.
    """
    if a.shape[1] < 8 or b.shape[1] < 8:
        return 0
    ncols = min(a.shape[1], b.shape[1])
    # nie mehr als ein Viertel der kuerzeren Aufnahme verschieben - echte
    # Encoder-Delays und Schnittversaetze sind klein gegen die Spieldauer
    lim = int(min(max_shift_cols, 0.25 * ncols))
    if lim < 1:
        return 0

    ba, bb = _bandpool(a), _bandpool(b)
    k = max(1, int(np.ceil(min(ba.shape[1], bb.shape[1]) / 400)))
    ca, cb = _colpool(ba, k), _colpool(bb, k)
    min_overlap = max(8, int(0.7 * min(ca.shape[1], cb.shape[1])))

    def score(x_all, y_all, lag, need):
        x, y = _overlap(x_all, y_all, lag)
        if x.shape[1] < need:
            return None
        # Ohne den mittleren Pegelunterschied: jede Datei ist auf ihre eigene
        # Spitze bezogen. Liegt eine laute Stelle nur in der laengeren, steht
        # sonst ueberall derselbe Abstand, und der richtige Versatz fiele
        # gegenueber einem beliebigen kaum auf.
        d = x - y
        return float(np.abs(d - d.mean()).mean())

    # leichte Bevorzugung kleiner Versaetze: periodisches Material (Loops,
    # Tremolo, Beats) passt sonst auch bei voellig falschem Lag gut zusammen
    def penalised(sc, lag):
        return sc * (1.0 + 0.08 * abs(lag) / max(lim, 1))

    best, best_lag = None, 0
    for lag in range(-(lim // k), lim // k + 1):
        sc = score(ca, cb, lag, min_overlap)
        if sc is not None:
            sc = penalised(sc, lag * k)
            if best is None or sc < best:
                best, best_lag = sc, lag

    fine_need = max(8, int(0.7 * min(ba.shape[1], bb.shape[1])))
    best, out = None, 0
    for lag in range(best_lag * k - k, best_lag * k + k + 1):
        if abs(lag) > lim:
            continue
        sc = score(ba, bb, lag, fine_need)
        if sc is not None:
            sc = penalised(sc, lag)
            if best is None or sc < best:
                best, out = sc, lag
    # nur ausrichten, wenn es den Abstand gegenueber "kein Versatz" senkt
    zero = score(ba, bb, 0, fine_need)
    if zero is not None and best is not None and zero <= best * 1.02:
        return 0
    return out


@dataclass
class Panel:
    db: np.ndarray
    label: str
    sr: int
    t0: float
    t1: float
    kind: str = "spec"      # spec | diff
    note: str = ""


def build_panels(analysis: Analysis, p: Params, prefix: str = "") -> list:
    ref = max((float(m.max()) for m in analysis.mags), default=1.0) if p.normalize else 1.0
    panels = []
    for mag, label in zip(analysis.mags, analysis.labels, strict=False):
        panels.append(Panel(
            db=to_db(mag, ref or 1.0),
            label=f"{prefix}{label}" if prefix else label,
            sr=analysis.sr, t0=analysis.t0, t1=analysis.t0 + analysis.duration,
        ))
    return panels


def _verdichten(mag: np.ndarray, faktor: int) -> np.ndarray:
    """Fasst je `faktor` Spalten mit dem Maximum zusammen - genau wie die
    Verdichtung beim Einlesen, das Ergebnis ist also dasselbe wie dort."""
    if faktor <= 1:
        return mag
    return np.maximum.reduceat(mag, np.arange(0, mag.shape[1], faktor), axis=1)


def _volle_spalten(a: Analysis, nfft: int, pool: int) -> int:
    """Spalten, deren Fenster alle ganz in der Aufnahme liegen."""
    if a.samples < nfft:
        return 0
    return (1 + (a.samples - nfft) // a.hop) // pool


def compare(path_a: str, path_b: str, p: Params, align: bool = True,
            show_diff: bool = True) -> tuple:
    """Analysiert zwei Dateien mit identischen Parametern und bildet die Differenz."""
    p = p.validate()
    ia, ib = probe(path_a), probe(path_b)
    # gemeinsame Samplerate: die kleinere der beiden, damit beide Bilder
    # dieselbe Frequenzachse haben
    sr = int(p.sr or min(ia["sample_rate"], ib["sample_rate"]))
    # Ein Differenzbild ueber mehrere Kanaele hinweg ist nicht definiert -
    # verglichen wird die Summe, sonst waere stillschweigend nur Kanal 1 drin.
    ch = "mix" if p.channels == "all" else p.channels
    pa = Params(**{**p.as_dict(), "sr": sr, "channels": ch})
    a = analyse(path_a, pa)
    b = analyse(path_b, pa)

    ma = a.mags[0]
    mb = b.mags[0]

    # Beide Spektrogramme muessen dieselbe Spaltendauer haben. Das Pooling
    # arbeitet in Zweierpotenzen, also bekommen unterschiedlich lange Dateien
    # sonst verschiedene Zeitraster - Ausrichtung und Differenz waeren dann
    # schlicht falsch. Die feinere Seite wird auf das groebere Raster gebracht.
    # Der Abstand der Spalten steht fest (Vorschub mal Verdichtung). Frueher
    # wurde er aus Dauer/Spaltenzahl geschaetzt; das letzte Fenster verfaelscht
    # diesen Wert je nach Laenge, und zwei Dateien mit gleichem Anfang wurden
    # gegeneinander verzogen und zeigten dort Unterschiede bis 38 dB.
    pool = max(a.pool, b.pool)
    ma = _verdichten(ma, pool // a.pool)
    mb = _verdichten(mb, pool // b.pool)
    hop_eff = a.hop * pool / sr

    shift = 0
    da = to_db(ma, float(ma.max()) or 1.0)
    db_ = to_db(mb, float(mb.max()) or 1.0)
    if align:
        shift = align_shift(da, db_)
        if shift > 0:
            da = da[:, shift:]
        elif shift < 0:
            db_ = db_[:, -shift:]
    offset = shift * hop_eff

    # Wer vorn beschnitten wurde, beginnt entsprechend spaeter. Mit der alten
    # Startzeit wurde der Rest ueber die volle Dauer gestreckt: Achse,
    # Zoom und Wiedergabe lagen dann um bis zu den Versatz daneben.
    t0_a = a.t0 + (offset if shift > 0 else 0.0)
    t0_b = b.t0 + (-offset if shift < 0 else 0.0)
    chan = a.labels[0] if a.labels else t("ch.mono_sum", p.lang)
    panels = [
        Panel(da, f"A: {ia['name']} · {chan}", sr, t0_a, a.t0 + a.duration),
        Panel(db_, f"B: {ib['name']} · {chan}", sr, t0_b, b.t0 + b.duration),
    ]

    stats = {
        "a": dict(ia),
        "b": dict(ib),
        "offset_s": round(offset, 4),
    }
    # das Spektrum aus der Analyse, nicht das auf das gemeinsame Zeitraster
    # umgerechnete: sonst hinge das Urteil an der Laenge der anderen Datei
    for key, mag_, info_, pfad in (("a", a.mags[0], ia, path_a),
                                   ("b", b.mags[0], ib, path_b)):
        band = band_report(pfad, pa, mag_, sr, info_["codec"])
        stats[key]["band"] = band
        stats[key]["verdict"] = band["verdict"]
        stats[key]["cutoff"] = cutoff_hz(band)

    # Die Kennzahlen der Differenz entstehen immer, das Bild nur auf Wunsch:
    # so haengen die Kennzahlen nicht davon ab, ob jemand das Differenzbild
    # eingeschaltet hat, und lassen sich fuer beide Faelle gemeinsam cachen.
    n = min(da.shape[1], db_.shape[1])
    if a.samples != b.samples or shift:
        # Die letzten Spalten enden mit der Aufnahme und sind dort nur zum
        # Teil gefuellt. Verglichen wird, was auf beiden Seiten vollstaendig
        # ist - sonst stuende am Ende der kuerzeren Datei ein Unterschied,
        # den es nicht gibt.
        voll = min(_volle_spalten(a, p.nfft, pool) - max(shift, 0),
                   _volle_spalten(b, p.nfft, pool) - max(-shift, 0))
        n = min(n, voll) if voll > 0 else n
    # 0 dB ist hier der lauteste Punkt des gemeinsamen Abschnitts, nicht der
    # der ganzen Datei: eine laute Stelle hinter dem Ende der kuerzeren Datei
    # verschob sonst die Differenz ueber die ganze Laenge.
    x, y = (d - d.max() for d in (da[:, :n], db_[:, :n]))
    floor = p.db_top - p.db_range
    d = np.maximum(x, floor) - np.maximum(y, floor)
    # Kennzahlen nur im gemeinsam belegten Band - sonst dominiert die
    # abgeschnittene Bandbreite der verlustbehafteten Datei alles
    cut = min(filter(None, (stats["a"]["cutoff"], stats["b"]["cutoff"],
                            sr / 2))) if any(
        (stats["a"]["cutoff"], stats["b"]["cutoff"])) else sr / 2
    kmax = max(4, int(cut / (sr / p.nfft)))
    dband = d[:kmax]
    median = float(np.median(dband))
    p90 = float(np.percentile(np.abs(dband), 90))
    stats["diff"] = {
        "band_hz": round(float(cut), 1),
        "median_db": round(median, 2),
        "mean_abs_db": round(float(np.abs(dband).mean()), 2),
        "p90_abs_db": round(p90, 2),
        "max_abs_db": round(float(np.abs(dband).max()), 2),
    }
    if show_diff:
        # Die Differenz laeuft auf der Zeitachse von A - auch im Zoom, wo
        # sie vorher bei 0 s statt beim gewaehlten Ausschnitt begann
        panels.append(Panel(
            d, t("plot.difference", p.lang), sr, t0_a, t0_a + n * hop_eff, kind="diff",
            note=t("plot.diff_note", p.lang, band=_khz(cut, p.lang),
                   median=median, p90=p90),
        ))
    return panels, stats


# --------------------------------------------------------------------------


def _energie(x: np.ndarray, schritt: int) -> np.ndarray:
    """Energie je Block von `schritt` Samples, ueber alle Kanaele."""
    n = x.shape[0] // schritt
    bloecke = x[:n * schritt].reshape(n, -1)
    return np.einsum("ij,ij->i", bloecke, bloecke)


def _suchfenster(a: np.ndarray, b: np.ndarray, win: int, sr: int) -> list:
    """Anfaenge (in A, in B) der Ausschnitte, an denen der Versatz gesucht wird.

    In aller Regel nur die Mitte beider Dateien. Ist sie still - eine lange
    Pause zwischen zwei Stuecken -, gibt es dort nichts zu korrelieren: dann
    kommen die Stellen in Frage, an denen beide Dateien etwas enthalten.
    """
    ende_a, ende_b = a.shape[0] - win, b.shape[0] - win
    mitte = (ende_a // 2, ende_b // 2)
    if not (ende_a or ende_b):
        return [mitte]
    schritt = max(1, sr // 10)
    summen = [np.concatenate(([0.0], np.cumsum(_energie(x, schritt), dtype=np.float64)))
              for x in (a, b)]

    def energie(summe: np.ndarray, s: int) -> float:
        k0 = min(s // schritt, summe.size - 1)
        k1 = min((s + win) // schritt, summe.size - 1)
        return float(summe[k1] - summe[k0])

    raster = np.linspace(0, max(ende_a, ende_b),
                         2 + 4 * max(ende_a, ende_b) // win).astype(int)
    orte = [mitte] + [(min(int(s), ende_a), min(int(s), ende_b)) for s in raster]
    werte = np.array([[energie(summe, ort[i]) for i, summe in enumerate(summen)]
                      for ort in orte])
    guete = (werte / (werte.max(axis=0) + EPS)).min(axis=1)
    # 30 dB unter der lautesten Stelle genuegen der Korrelation noch gut
    if guete[0] >= 1e-3:
        return [mitte]
    beste = [int(i) for i in np.argsort(-guete)[:6] if guete[i] >= 1e-3]
    return list(dict.fromkeys(orte[i] for i in beste)) or [mitte]


def _coarse_lag(a: np.ndarray, b: np.ndarray, sr: int) -> int:
    """Versatz von A gegen B in Samples, per Kreuzkorrelation (n, Kanaele).

    Korreliert wird ein Ausschnitt von hoechstens 30 s, jeder Kanal fuer sich
    und zusaetzlich die Summe. Nur auf die Summe zu sehen genuegt nicht: bei
    gegenphasigem Stereo (R = -L) ist sie null, und die Suche fand irgendeinen
    Versatz. Die Betraege zaehlen, damit sich ein verpolter Kanal nicht gegen
    den anderen aufhebt. Positiv heisst: A beginnt spaeter.
    """
    win = min(int(30 * sr), a.shape[0], b.shape[0])
    n = 1 << int(np.ceil(np.log2(2 * win)))

    def spektrum(seg: np.ndarray) -> np.ndarray:
        seg = seg.astype(np.float64)
        seg -= seg.mean()
        return np.fft.rfft(seg, n)

    def korrelation(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        # An Ort und Stelle gerechnet: bei 192 kHz belegt jedes dieser Felder
        # 134 MB
        X, Y = spektrum(x), spektrum(y)
        X *= np.conj(Y, out=Y)
        del Y
        xc = np.fft.irfft(X, n)
        return np.abs(xc, out=xc)

    bester, versatz = -1.0, 0
    for sa, sb in _suchfenster(a, b, win, sr):
        xa, xb = a[sa:sa + win], b[sb:sb + win]
        guete = korrelation(xa[:, 0], xb[:, 0])
        if xa.shape[1] > 1:
            guete += korrelation(xa[:, 1], xb[:, 1])
            # Halbe Summe: sie findet auch vertauschte Kanaele
            guete += korrelation(xa.mean(axis=1), xb.mean(axis=1))
        guete = np.concatenate((guete[-(win - 1):], guete[:win]))
        i = int(np.argmax(guete))
        # Bei mehreren Ausschnitten zaehlt, wo sich beide am aehnlichsten sind,
        # nicht wo es am lautesten ist
        spitze = float(guete[i]) / (float(np.linalg.norm(xa) * np.linalg.norm(xb)) + EPS)
        if spitze > bester:
            bester, versatz = spitze, i - (win - 1) + sa - sb
    return versatz


@dataclass
class _Paar:
    """Zwei Fassungen, ausgerichtet und mit abgeglichenem Pegel."""
    a: np.ndarray           # (Samples, Kanaele), float32
    b: np.ndarray
    sr: int
    versatz: int            # Samples; positiv: A beginnt spaeter
    gain: float             # auf B anzuwenden
    korrelation: float
    rms_a: float
    peak_a: float

    def bloecke(self, schritt: int):
        """(Anfang, A, Residual) blockweise in doppelter Genauigkeit."""
        for s in range(0, self.a.shape[0], schritt):
            a = self.a[s:s + schritt].astype(np.float64)
            yield s, a, a - self.gain * self.b[s:s + schritt].astype(np.float64)


def _dekodieren(path: str, sr: int, ch: int, p: Params, sekunden: float) -> np.ndarray:
    proc = _decoder(path, sr, ch, p.start, sekunden)
    try:
        raw = proc.stdout.read()
    finally:
        proc.stdout.close()
        proc.wait()
        err = _decoder_error(proc)
    n = len(raw) // (4 * ch)
    if not n:
        raise AudioError(t("err.no_samples_from", p.lang,
                           name=os.path.basename(path), err=err[:200]))
    # ohne Kopie: das Array teilt sich den Speicher mit den gelesenen Bytes
    return np.frombuffer(raw, dtype=np.float32, count=n * ch).reshape(-1, ch)


def _ausrichten(path_a: str, path_b: str, p: Params, max_seconds: float,
                mindestens: float) -> _Paar:
    """Gemeinsame Grundlage von Nullprobe und Residual.

    Beide rechnen auf denselben Kanaelen. Frueher sah die Nullprobe nur die
    Monosumme: vertauschte Kanaele galten mit -214 dB als identisch, waehrend
    das exportierte Residual derselben Dateien so laut war wie die Aufnahme.
    `mindestens` ist der noetige gemeinsame Bereich in Sekunden.
    """
    ia, ib = probe(path_a), probe(path_b)
    sr = int(p.sr or min(ia["sample_rate"], ib["sample_rate"]))
    ch = 2 if min(ia["channels"], ib["channels"]) >= 2 else 1
    laenge = min(float(p.duration or max_seconds), max_seconds)
    a = _dekodieren(path_a, sr, ch, p, laenge)
    b = _dekodieren(path_b, sr, ch, p, laenge)
    if min(a.shape[0], b.shape[0]) < mindestens * sr:
        raise AudioError(t("err.too_short_null", p.lang))

    def still(x: np.ndarray) -> bool:
        return float(np.vdot(x, x)) < 1e-12 * x.size      # unter -120 dBFS

    # Vor der Ausrichtung: Stille hat keinen Versatz
    if still(a) or still(b):
        raise AudioError(t("err.silent", p.lang))
    lag = _coarse_lag(a, b, sr)
    if lag > 0:
        a = a[lag:]
    elif lag < 0:
        b = b[-lag:]
    m = min(a.shape[0], b.shape[0])
    a, b = a[:m], b[:m]
    if m < mindestens * sr:
        raise AudioError(t("err.no_overlap", p.lang))
    if still(a) or still(b):
        raise AudioError(t("err.silent", p.lang))

    saa = sbb = sab = peak_a = 0.0
    for s in range(0, m, 1 << 17):
        x = a[s:s + (1 << 17)].astype(np.float64)
        y = b[s:s + (1 << 17)].astype(np.float64)
        saa += float((x * x).sum())
        sbb += float((y * y).sum())
        sab += float((x * y).sum())
        peak_a = max(peak_a, float(np.abs(x).max()))
    # Pegel per kleinster Quadrate angleichen (unterschiedliche Aussteuerung)
    gain = sab / (sbb + EPS)
    if not np.isfinite(gain) or not 1e-3 <= abs(gain) <= 1000:
        gain = float(np.sqrt(saa / (sbb + EPS)))    # Rueckfall: reiner Pegelabgleich
    return _Paar(a, b, sr, lag, gain, float(sab / (np.sqrt(saa * sbb) + EPS)),
                 float(np.sqrt(saa / a.size)) + EPS, peak_a)


def null_test(path_a: str, path_b: str, p: Params | None = None,
              max_seconds: float = 300.0) -> dict:
    """Sample-genaue Nullprobe: A und B ausrichten, Pegel angleichen, subtrahieren.

    Das Spektrogramm zeigt Unterschiede, die Nullprobe misst sie. Bleibt nach
    Ausrichtung und Verstaerkungsabgleich kaum Restsignal uebrig, stammen
    beide Dateien vom selben Master - unabhaengig von Container und Codec.
    """
    p = (p or Params()).validate()
    paar = _ausrichten(path_a, path_b, p, max_seconds, mindestens=1.0)
    srr = peak_r = 0.0
    for _, _, r in paar.bloecke(1 << 17):
        srr += float((r * r).sum())
        peak_r = max(peak_r, float(np.abs(r).max()))
    rms_r = float(np.sqrt(srr / paar.a.size)) + EPS
    corr = paar.korrelation
    depth = float(20 * np.log10(rms_r / paar.rms_a))

    # Die Korrelation entscheidet zuerst, ob ueberhaupt dasselbe Material
    # vorliegt - erst danach sagt die Nulltiefe etwas ueber den Unterschied.
    # Der Betrag zaehlt: eine verpolte Kopie korreliert mit -1 und nullt sich
    # genauso aus, galt vorher aber als "kein gemeinsamer Ursprung".
    if abs(corr) < 0.5:
        level, text = "warn", t("null.unrelated", p.lang, corr=corr)
    elif depth < -60:
        level, text = "ok", t("null.identical", p.lang)
    elif depth < -18:
        level, text = "ok", t("null.lossy", p.lang, depth=depth)
    elif depth < -8:
        level, text = "warn", t("null.mastering", p.lang, depth=depth)
    else:
        level, text = "warn", t("null.distant", p.lang, depth=depth)
    verpolt = corr <= -0.5
    if verpolt:
        text += t("null.inverted", p.lang)

    return {
        "sample_rate": paar.sr,
        "offset_samples": paar.versatz,
        "offset_ms": round(paar.versatz / paar.sr * 1000, 3),
        "gain_db": round(float(20 * np.log10(abs(paar.gain) + EPS)), 3),
        "correlation": round(corr, 5),
        "inverted": verpolt,
        "residual_db": round(depth, 2),
        "residual_peak_db": round(float(20 * np.log10(peak_r + EPS)), 2),
        "analysed_seconds": round(paar.a.shape[0] / paar.sr, 2),
        "verdict": {"level": level, "text": text},
    }


def _write_flac(out_path: str, sr: int, ch: int, blocks) -> None:
    """Kodiert float32-Bloecke als FLAC - erst unter eigenem Namen, dann
    umbenannt.

    Ein abgebrochener Lauf - Fehler, Neustart, zwei gleichzeitige Anfragen -
    hinterlaesst so nie eine halbe Datei unter dem endgueltigen Namen, die
    danach als gueltiges Ergebnis ausgeliefert wuerde.
    """
    ziel = os.path.abspath(out_path)
    # Eigener Name statt mkstemp: das legt Dateien mit den Rechten 0600 an, und
    # das fertige Residual war dann nur fuer den eigenen Benutzer lesbar
    tmp = f"{ziel}.{secrets.token_hex(6)}.part"
    os.close(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666))
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr),
           "-ac", str(ch), "-i", "-", "-c:a", "flac", "-f", "flac", tmp]
    # Fehlerausgabe in eine Datei statt in eine Pipe, die niemand liest,
    # waehrend stdin beschrieben wird (siehe _decoder)
    with tempfile.TemporaryFile() as errfile:
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errfile)
            try:
                for blk in blocks:
                    proc.stdin.write(blk)
            except BrokenPipeError:
                pass                          # ffmpeg ist ausgestiegen, s. u.
            finally:
                try:
                    proc.stdin.close()            # schreibt den Rest des Puffers
                except BrokenPipeError:
                    pass
                proc.wait()
            if proc.returncode != 0:
                errfile.seek(0)
                err = errfile.read().decode(errors="replace")
                raise AudioError(f"ffmpeg: {err[:200]}")
            os.replace(tmp, ziel)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def null_residual(path_a: str, path_b: str, out_path: str,
                  p: Params | None = None, max_seconds: float = 900.0,
                  gain_db: float = 0.0) -> dict:
    """Schreibt die Differenz zweier Fassungen als hoerbare Audiodatei.

    Das Differenzbild zeigt, *dass* sich zwei Fassungen unterscheiden - diese
    Datei laesst hoeren, *was* der Unterschied ist. Bei einer Restauration
    steht im Residual genau das, was der Entknackser oder die
    Rauschunterdrueckung entfernt hat: idealerweise nur Stoerungen, im
    ungoenstigen Fall auch Anteile der Musik.

    Beide Fassungen liegen einmal als float32 im Speicher; Pegelabgleich,
    Residual und Zerlegung entstehen blockweise. Frueher lagen beide Dateien,
    ihre Summen und das Residual gleichzeitig in doppelter Genauigkeit vor -
    bei 15 Minuten 96 kHz Stereo mehrere Gigabyte.
    """
    p = (p or Params()).validate()
    paar = _ausrichten(path_a, path_b, p, max_seconds, mindestens=0.1)
    A, B, sr, gain = paar.a, paar.b, paar.sr, paar.gain
    m, ch = A.shape

    nf, hp = 4096, 2048                     # Rahmen der Zerlegung
    schritt = hp * 64                       # Blockgroesse, Vielfaches von hp

    # Residual blockweise bilden und direkt zum Encoder schicken. Nebenbei
    # die Energie je halbem Rahmen sammeln: zwei benachbarte Haelften ergeben
    # einen Rahmen der Zerlegung, ohne das Residual ganz vorzuhalten.
    boost = 10 ** (gain_db / 20.0)
    nblk = m // hp
    e_a, e_r = np.zeros(nblk), np.zeros(nblk)
    srr = peak_r = 0.0

    def residual_bloecke():
        nonlocal srr, peak_r
        for s, a, r in paar.bloecke(schritt):
            srr += float((r * r).sum())
            peak_r = max(peak_r, float(np.abs(r).max()))
            k0 = s // hp
            k1 = min((s + a.shape[0]) // hp, nblk)
            voll = (k1 - k0) * hp
            if voll > 0:
                # je Kanal, nicht von der Summe: bei gegenphasigem Stereo ist
                # die Summe null, und jede Aussage darueber waere erfunden
                e_a[k0:k1] = _energie(a[:voll], hp) / ch
                e_r[k0:k1] = _energie(r[:voll], hp) / ch
            yield np.clip(r * boost, -1.0, 1.0).astype(np.float32).tobytes()

    _write_flac(out_path, sr, ch, residual_bloecke())

    rms_r = float(np.sqrt(srr / A.size)) + EPS
    depth = 20 * np.log10(rms_r / paar.rms_a)
    crest_r = 20 * np.log10((peak_r + EPS) / rms_r)
    crest_a = 20 * np.log10((paar.peak_a + EPS) / paar.rms_a)

    # --- Zerlegung: was erklaert die Differenz? -------------------------------
    stats_extra: dict = {}
    if m > nf * 4:
        ea = 10 * np.log10((e_a[:-1] + e_a[1:]) / nf + 1e-30)
        er = 10 * np.log10((e_r[:-1] + e_r[1:]) / nf + 1e-30)
        nfr = ea.size
        order = np.argsort(ea)
        k = max(1, nfr // 3)
        stats_extra["quiet_rel_db"] = round(float(np.mean(er[order[:k]] - ea[order[:k]])), 1)
        stats_extra["loud_rel_db"] = round(float(np.mean(er[order[-k:]] - ea[order[-k:]])), 1)

        # Spektralform des Entfernten gegen die des Programms - in den lauten
        # Abschnitten. Aehnliche Form heisst: es wurde Programm entfernt, nicht
        # nur ein Rauschteppich. Gemittelt wird in Gruppen von Rahmen.
        win = np.hanning(nf)[:, None]
        sa_sum = np.zeros(nf // 2 + 1)
        sr_sum = np.zeros(nf // 2 + 1)
        laut = np.sort(order[-k:])
        for teil in np.array_split(laut, max(1, laut.size // 64)):
            idx = teil[:, None] * hp + np.arange(nf)
            fa = A[idx].astype(np.float64)                 # (Rahmen, nf, Kanaele)
            fr = fa - gain * B[idx].astype(np.float64)
            sa_sum += (np.abs(np.fft.rfft(fa * win, axis=1)) ** 2).sum(axis=(0, 2))
            sr_sum += (np.abs(np.fft.rfft(fr * win, axis=1)) ** 2).sum(axis=(0, 2))
        dfr = sr / nf
        lo_i, hi_i = int(200 / dfr), int(min(8000, sr / 2 - 100) / dfr)
        if hi_i - lo_i > 16:
            sa = 10 * np.log10(sa_sum[lo_i:hi_i] / k + 1e-30)
            sb = 10 * np.log10(sr_sum[lo_i:hi_i] / k + 1e-30)
            with np.errstate(invalid="ignore"):
                c = float(np.corrcoef(sa - sa.mean(), sb - sb.mean())[0, 1])
            stats_extra["shape_correlation"] = round(c if np.isfinite(c) else 0.0, 3)

    spiky = crest_r - crest_a
    shape = stats_extra.get("shape_correlation")
    loud = stats_extra.get("loud_rel_db")
    quiet = stats_extra.get("quiet_rel_db")

    parts = []
    if spiky > 20:
        parts.append(t("res.impulses", p.lang))
        level = "ok"
    else:
        level = "ok"
        if quiet is not None and quiet > -6:
            parts.append(t("res.gate", p.lang))
        if loud is not None:
            parts.append(t("res.loud", p.lang, db=abs(loud)))
            if loud > -12:
                level = "warn"
        if shape is not None and shape > 0.8 and (loud is None or loud > -20):
            parts.append(t("res.follows", p.lang, r=shape))
            level = "warn"
        elif shape is not None and shape < 0.5:
            parts.append(t("res.noise", p.lang))
    if not parts:
        parts.append(t("res.mixed", p.lang))
    verdict = {"level": level, "text": " ".join(parts)}

    return {
        "path": out_path,
        "sample_rate": sr, "channels": ch,
        "crest_db": round(float(crest_r), 1),
        "source_crest_db": round(float(crest_a), 1),
        **stats_extra,
        "verdict": verdict,
        "offset_samples": paar.versatz,
        "offset_ms": round(paar.versatz / sr * 1000, 3),
        "gain_db": round(float(20 * np.log10(abs(gain) + EPS)), 3),
        "residual_db": round(float(depth), 2),
        "residual_peak_db": round(float(20 * np.log10(peak_r + EPS)), 2),
        "applied_gain_db": gain_db,
        "seconds": round(m / sr, 2),
    }


# --------------------------------------------------------------------------
