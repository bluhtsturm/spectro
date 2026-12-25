"""Sidecar-Ablage: Analyseergebnisse überdauern den Neustart.

Ein Scan über eine grosse Sammlung kostet Minuten bis Stunden. Ohne Ablage
faengt jeder Aufruf von vorn an, obwohl sich an den Dateien nichts geaendert
hat. Diese Ablage haelt je Datei ein kleines JSON vor und erklaert es fuer
ungueltig, sobald sich Aenderungszeit, Groesse oder die Analyseversion
unterscheiden.

Die Ergebnisse liegen bewusst **nicht** neben den Audiodateien: Medienordner
sind in aller Regel read-only eingehaengt, und selbst wo nicht, gehoert eine
fremde Datei nicht in die Sammlung. Stattdessen spiegelt die Ablage die
Ordnerstruktur unterhalb eines eigenen Verzeichnisses.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from . import core

SAFE = re.compile(r"[^A-Za-z0-9._-]+")
# So benennt _slug() seine Dateien. Nur solche fasst die Ablage beim Zaehlen,
# Leeren und Aufraeumen an: zeigt --index versehentlich auf einen fremden
# Ordner, bleiben dessen JSON-Dateien unberuehrt.
EINTRAG = re.compile(r".+\.[0-9a-f]{10}\.json")

# Rueckgabe von quelle() in prune(): dieser Eintrag gehoert einem anderen
# Werkzeug und bleibt unangetastet.
FREMD = object()


def _slug(text: str) -> str:
    """Dateinamenstauglicher Name, der den Ursprung noch erkennen laesst."""
    clean = SAFE.sub("_", text)[-60:].strip("_") or "datei"
    return f"{clean}.{_pruefsumme(text)}.json"


def _pruefsumme(text: str) -> str:
    # surrogateescape: Dateinamen, die kein UTF-8 sind, kommen von Python mit
    # Ersatzzeichen, die sich sonst nicht kodieren lassen
    return hashlib.sha1(text.encode("utf-8", "surrogateescape")).hexdigest()[:10]


class SidecarStore:
    """Ergebnisablage unterhalb eines Verzeichnisses, je Wurzel ein Unterordner."""

    def __init__(self, base: str | os.PathLike | None):
        self.base = Path(base).resolve() if base else None
        self.enabled = self.base is not None
        if self.enabled:
            self.base.mkdir(parents=True, exist_ok=True)
            # Vorhandensein genuegt nicht: ein Ordner kann bestehen und
            # trotzdem nicht beschreibbar sein. Ohne diese Probe meldete sich
            # die Ablage als aktiv, verwarf aber jeden Eintrag - der Scan
            # rechnete jedes Mal neu, ohne dass es irgendwo auffiel.
            probe = self.base / ".schreibprobe"
            try:
                probe.write_text("", encoding="utf-8")
            finally:
                try:
                    probe.unlink()
                except OSError:
                    pass

    @staticmethod
    def _root_dir(root: str) -> str:
        """Ordnername einer Wurzel.

        Die Ordnerschluessel der Weboberflaeche bleiben unveraendert lesbar.
        Absolute Pfade (Scans der Kommandozeile) bekommen eine Pruefsumme:
        verschiedene Pfade koennen nach dem Bereinigen gleich aussehen, und
        ein langer Pfad sprengte sonst die zulaessige Laenge eines Namens.
        """
        clean = SAFE.sub("_", root)
        if "/" in root or os.sep in root or len(clean) > 80:
            clean = f"{clean.strip('_')[-60:]}.{_pruefsumme(root)}"
        return clean

    def path_for(self, root: str, rel: str) -> Path | None:
        if not self.enabled:
            return None
        parent = self.base / self._root_dir(root)
        rel_dir = Path(rel).parent
        if str(rel_dir) not in (".", ""):
            parent = parent / SAFE.sub("_", str(rel_dir))[-120:]
        return parent / _slug(rel)

    def load(self, root: str, rel: str, source: Path, kind: str) -> dict | None:
        """Liefert das gespeicherte Ergebnis, sofern es noch gilt."""
        p = self.path_for(root, rel)
        if p is None or not p.exists():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8", errors="surrogateescape"))
            st = source.stat()
        except (OSError, ValueError):
            return None
        # Ein beschaedigter Eintrag, der zwar JSON, aber kein Objekt ist,
        # warf sonst AttributeError - und riss den ganzen Scan mit
        if not isinstance(data, dict):
            return None
        if data.get("kind") != kind:
            return None
        if data.get("analysis_version") != core.ANALYSIS_VERSION:
            return None
        # Nanosekunden statt ganzer Sekunden: eine Aenderung innerhalb
        # derselben Sekunde bliebe sonst unbemerkt
        if data.get("mtime_ns") != st.st_mtime_ns or data.get("size") != st.st_size:
            return None
        result = data.get("result")
        return result if isinstance(result, dict) else None

    def save(self, root: str, rel: str, source: Path, kind: str,
             result: dict, stand: os.stat_result | None = None) -> bool:
        """Legt ein Ergebnis ab.

        `stand` ist der Zustand der Datei vor der Messung. Ohne ihn zaehlt der
        jetzige - wurde die Datei waehrenddessen ersetzt, gaelte das alte
        Ergebnis dann fuer die neue Fassung.
        """
        p = self.path_for(root, rel)
        if p is None:
            return False
        tmp = None
        try:
            st = stand or source.stat()
            p.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "kind": kind,
                "analysis_version": core.ANALYSIS_VERSION,
                "root": root, "path": rel,
                "mtime_ns": st.st_mtime_ns, "size": st.st_size,
                "result": result,
            }
            # atomar schreiben, damit ein Abbruch keine halbe Datei hinterlaesst
            fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as fh:
                json.dump(payload, fh, ensure_ascii=False)
            os.replace(tmp, p)
            return True
        except OSError:
            if tmp is not None:                 # etwa bei vollem Datentraeger
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            return False

    def _eintraege(self) -> list[Path]:
        return [f for f in self.base.rglob("*.json") if EINTRAG.fullmatch(f.name)]

    def stats(self) -> dict:
        if not self.enabled:
            return {"enabled": False, "entries": 0, "bytes": 0}
        entries = bytes_ = 0
        for f in self._eintraege():
            try:
                bytes_ += f.stat().st_size
            except OSError:
                continue
            entries += 1
        return {"enabled": True, "entries": entries, "bytes": bytes_,
                "path": str(self.base)}

    def clear(self) -> int:
        """Loescht alle Eintraege - fuer den Fall, dass neu gemessen werden soll."""
        if not self.enabled:
            return 0
        weg = []
        for f in self._eintraege():
            try:
                f.unlink()
                weg.append(f)
            except OSError:
                pass
        self._leere_ordner_entfernen(weg)
        return len(weg)

    def prune(self, quelle) -> dict:
        """Entfernt Eintraege, die nie wieder gelten koennen.

        Das sind Eintraege zu geloeschten oder inzwischen geaenderten
        Dateien, aus einer frueheren Analyseversion oder zu einer Wurzel, die
        es nicht mehr gibt (umbenannter Medienordner). Ohne Aufraeumen wuchs
        die Ablage mit jeder Umbenennung und jedem Update weiter.

        quelle(root, rel) liefert die Datei zu einem Eintrag, None fuer eine
        unbekannte Wurzel oder FREMD fuer Eintraege, die jemand anderem
        gehoeren.
        """
        stand = {"checked": 0, "removed": 0, "kept": 0}
        if not self.enabled:
            return stand
        weg = []
        for f in self._eintraege():
            stand["checked"] += 1
            try:
                data = json.loads(f.read_text(encoding="utf-8", errors="surrogateescape"))
                datei = quelle(data.get("root"), data.get("path") or "")
                if datei is FREMD:
                    stand["kept"] += 1
                    continue
                gueltig = (data.get("analysis_version") == core.ANALYSIS_VERSION
                           and datei is not None)
                if gueltig:
                    st = datei.stat()
                    gueltig = (data.get("mtime_ns") == st.st_mtime_ns
                               and data.get("size") == st.st_size)
            except (OSError, ValueError, AttributeError):
                gueltig = False                 # unlesbar oder Quelle fehlt
            if gueltig:
                stand["kept"] += 1
                continue
            try:
                f.unlink()
                stand["removed"] += 1
                weg.append(f)
            except OSError:
                stand["kept"] += 1
        self._leere_ordner_entfernen(weg)
        return stand

    def _leere_ordner_entfernen(self, geloescht: list[Path]) -> None:
        """Entfernt Ordner, die durch das Loeschen dieser Eintraege leer wurden."""
        ordner = {d for f in geloescht for d in f.parents if self.base in d.parents}
        for d in sorted(ordner, key=lambda d: len(d.parts), reverse=True):
            try:
                d.rmdir()
            except OSError:
                pass                            # nicht leer
