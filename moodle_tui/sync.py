"""`moodle sync`: alle Kursdateien in einen lesbaren Ordnerbaum laden – nur Neues und Geändertes."""

import html
import json
import os
import re
import shutil
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from .api import SITE, STATE_DIR, Moodle, MoodleError, NotLoggedIn, file_cache_path, write_atomic

MANIFEST = "sync.json"


def sync_dir():
    return Path(os.environ.get("MOODLE_SYNC_DIR") or Path.home() / "Moodle").expanduser()


def clean(name, fallback="Ohne Namen"):
    """Macht aus einem Moodle-Namen einen sicheren Datei-/Ordnernamen (kein /, kein .., nicht zu lang)."""
    name = re.sub(r"[\x00-\x1f/\\]+", "_", html.unescape(name or "")).strip().lstrip(".")
    stem, ext = os.path.splitext(name)
    while len((stem + ext).encode()) > 180 and stem:
        stem = stem[:-1]
    return stem + ext or fallback


def course_files(api, course):
    """(relativer Pfad, Datei-Eintrag) für alle Dateien eines Kurses, ohne Namenskollisionen."""
    sections = api.course_contents(course["id"])
    modules = [(s, m) for s in sections for m in s.get("modules", []) if m.get("uservisible", True)]
    try:
        assignments = api.assignments(course["id"])
    except NotLoggedIn:
        raise
    except MoodleError:
        assignments = {}
    root = Path(clean(course["shortname"]))
    found = []
    for sec, m in modules:
        if m["modname"] in ("resource", "folder"):
            files = [c for c in m.get("contents", []) if c.get("type") == "file"]
        elif m["modname"] == "assign":
            files = assignments.get(m["id"], {}).get("introattachments") or []
        else:
            continue
        files = [f for f in files if urlsplit(f.get("fileurl", "")).netloc == urlsplit(SITE).netloc]
        base = root / clean(sec.get("name"), "Allgemein")
        # Eine einzelne Datei liegt direkt im Abschnitt, mehrere bekommen den Modulnamen als Ordner
        if m["modname"] != "resource" or len(files) > 1:
            base /= clean(m.get("name"))
        for f in files:
            parts = [clean(p) for p in (f.get("filepath") or "/").split("/") if p]
            found.append((base.joinpath(*parts, clean(f["filename"], "Datei")), m["id"], f))
    counts = Counter(str(path).lower() for path, _, _ in found)
    for path, cmid, f in found:
        if counts[str(path).lower()] > 1:
            path = path.with_name(f"{path.stem} ({cmid}){path.suffix}")
        yield path, f


def sync_courses(api, courses, report=lambda text: None):
    """Lädt fehlende und geänderte Dateien; gibt (Anzahl neu, Fehlerliste) zurück."""
    dest = sync_dir()
    state = STATE_DIR / MANIFEST
    try:
        manifest = json.loads(state.read_text())
    except (OSError, ValueError):
        manifest = {}
    new, errors = 0, []
    for course in courses:
        try:
            files = list(course_files(api, course))
        except NotLoggedIn:
            raise
        except MoodleError as e:
            errors.append(f"{html.unescape(course['shortname'])}: {e}")
            continue
        for rel, f in files:
            target = dest / rel
            version = [f.get("timemodified") or 0, f.get("filesize") or 0]
            known = manifest.get(str(target))
            if target.exists() and (known == version or (known is None and target.stat().st_size == version[1])):
                manifest[str(target)] = version
                continue
            report(f"Lade {rel.name} …")
            try:
                source = api.download(f["fileurl"], file_cache_path(course["id"], f), version[0])
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():  # alte bzw. selbst bearbeitete Fassung nie überschreiben
                    stamp = time.strftime("%Y-%m-%d-%H%M%S")
                    target.rename(target.with_name(f"{target.stem}.alt-{stamp}{target.suffix}"))
                shutil.copy2(source, target)
            except NotLoggedIn:
                raise
            except Exception as e:  # Netz-, HTTP- und Plattenfehler: die übrigen trotzdem laden
                errors.append(f"{rel.name}: {e}")
                continue
            manifest[str(target)] = version
            new += 1
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        write_atomic(state, json.dumps(manifest))
    return new, errors


def main(args):
    try:
        ids = [int(a) for a in args]
    except ValueError:
        print("Aufruf: moodle sync [KURS-ID …]")
        return 2
    try:
        api = Moodle()
        courses = [api.course_by_id(i) for i in ids] if ids else api.courses()
        new, errors = sync_courses(api, courses, print)
    except MoodleError as e:
        print(f"Fehler: {e}", file=sys.stderr)
        return 1
    print(f"{new} neue Dateien in {sync_dir()}")
    for error in errors:
        print(f"Fehler: {error}", file=sys.stderr)
    return 1 if errors else 0
