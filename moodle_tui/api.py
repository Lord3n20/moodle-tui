"""Schlanker Client für die Moodle-Webservice-Schnittstelle (dieselbe wie die Moodle-App)."""

import hashlib
import http.client
import json
import os
import ssl
import tempfile
import shutil
import threading
import time
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

SITE = "https://moodle.rwth-aachen.de"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "moodle-tui"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "moodle-tui"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "moodle-tui"
TOKEN_FILE = CONFIG_DIR / "token"


class MoodleError(Exception):
    def __init__(self, message, code=""):
        super().__init__(message)
        self.code = code


class NotLoggedIn(MoodleError):
    pass


def load_token():
    try:
        return TOKEN_FILE.read_text().strip() or None
    except FileNotFoundError:
        return None


def save_token(token):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.touch(mode=0o600)
    TOKEN_FILE.chmod(0o600)
    TOKEN_FILE.write_text(token + "\n")


def state_label(status):
    return {"submitted": "✅ abgegeben", "draft": "✏ Entwurf", "new": "❌ nicht abgegeben",
            "reopened": "❌ erneut offen", None: "❌ nicht abgegeben"}.get(status, status)


def write_atomic(path, text):
    """Erst daneben schreiben, dann umbenennen – nie halbe Dateien (auch bei parallelen Aufrufen)."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def file_cache_path(courseid, f):
    """Cache-Ort einer Kursdatei; der URL-Hash hält gleichnamige Dateien verschiedener Module auseinander."""
    url = f["fileurl"].split("?")[0]
    name = Path(f["filename"]).name or "Datei"
    return CACHE_DIR / "files" / str(courseid) / hashlib.md5(url.encode()).hexdigest()[:10] / name


_local = threading.local()
_ssl = ssl.create_default_context()
NET_ERRORS = (OSError, http.client.HTTPException)


def request(url, data=None, timeout=20):
    """GET (oder POST mit data) über eine offen gehaltene Verbindung je Thread und Host.

    Gibt die Antwort zurück; der Aufrufer muss sie ganz lesen, bevor er die nächste Anfrage stellt."""
    for _ in range(5):  # Weiterleitungen
        parts = urlsplit(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        body = urlencode(data).encode() if data is not None else None
        headers = {"User-Agent": "moodle-tui"}
        if body is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conns = _local.__dict__.setdefault("conns", {})
        for attempt in (0, 1):
            conn = conns.get(parts.netloc)
            if conn is None:
                conn = conns[parts.netloc] = http.client.HTTPSConnection(parts.netloc, context=_ssl)
            conn.timeout = timeout
            if conn.sock:
                conn.sock.settimeout(timeout)
            try:
                conn.request("GET" if body is None else "POST", path, body, headers)
                r = conn.getresponse()
                break
            except NET_ERRORS as e:
                conn.close()
                # Der Server schließt ruhende Verbindungen – dann einmal neu verbinden
                if attempt or isinstance(e, TimeoutError):
                    raise
        if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
            r.read()
            url, data = urljoin(url, r.getheader("Location")), None
            continue
        if r.status >= 400:
            r.read()
            raise MoodleError(f"HTTP {r.status} bei {parts.path}", "http")
        return r
    raise MoodleError("Zu viele Weiterleitungen.", "http")


def _flatten(params, prefix=""):
    """Moodle erwartet Listen/Dicts als key[0][feld]=wert."""
    out = {}
    items = params.items() if isinstance(params, dict) else enumerate(params)
    for key, value in items:
        name = f"{prefix}[{key}]" if prefix else str(key)
        if isinstance(value, (dict, list, tuple)):
            out.update(_flatten(value, name))
        elif isinstance(value, bool):
            out[name] = int(value)
        else:
            out[name] = value
    return out


class Moodle:
    def __init__(self, token=None):
        self.token = token or load_token()
        if not self.token:
            raise NotLoggedIn("Nicht angemeldet – erst `moodle login` ausführen.", "notoken")
        self._userid = None
        (CACHE_DIR / "json").mkdir(parents=True, exist_ok=True)

    def call(self, function, **params):
        """Ruft eine Webservice-Funktion auf; bei Netzfehlern gibt es die letzte Antwort aus dem Cache."""
        key = hashlib.md5(json.dumps(params, sort_keys=True).encode()).hexdigest()[:10]
        cache = CACHE_DIR / "json" / f"{function}-{key}.json"
        data = {"wstoken": self.token, "wsfunction": function, "moodlewsrestformat": "json",
                "moodlewssettingfilter": "true", "moodlewssettinglang": "de", **_flatten(params)}
        try:
            result = json.loads(request(f"{SITE}/webservice/rest/server.php", data).read())
        except (*NET_ERRORS, ValueError) as e:  # ValueError: Wartungsseite o. Ä. statt JSON
            try:
                return json.loads(cache.read_text())
            except (OSError, ValueError):
                pass
            if isinstance(e, ValueError):
                raise MoodleError("Moodle antwortet nicht wie erwartet (Wartung?).", "invalid")
            raise MoodleError("Keine Verbindung zu Moodle.", "offline")
        if isinstance(result, dict) and "exception" in result:
            code = result.get("errorcode", "")
            if code in ("invalidtoken", "accessexception"):
                raise NotLoggedIn("Anmeldung abgelaufen – `moodle login` ausführen.", code)
            raise MoodleError(result.get("message", "Unbekannter Fehler"), code)
        write_atomic(cache, json.dumps(result))
        return result

    @property
    def userid(self):
        if self._userid is None:
            self._userid = self.call("core_webservice_get_site_info")["userid"]
        return self._userid

    # --- Übersicht -------------------------------------------------------

    def courses(self):
        res = self.call("core_course_get_enrolled_courses_by_timeline_classification", classification="inprogress", sort="fullname")
        return sorted(res["courses"], key=lambda c: c["fullname"].lower())

    def deadlines(self, days=60):
        now = int(time.time())
        res = self.call(
            "core_calendar_get_action_events_by_timesort",
            timesortfrom=now - 86400,
            timesortto=now + days * 86400,
            limitnum=50,
        )
        return res["events"]

    def notifications(self, limit=40):
        res = self.call("message_popup_get_popup_notifications", useridto=self.userid, limit=limit)
        return res["notifications"]

    def mark_notification_read(self, notification_id):
        self.call("core_message_mark_notification_read", notificationid=notification_id)

    # --- Noten -----------------------------------------------------------

    def course_grades(self):
        """Gesamtnote je Kurs: {Kurs-ID: Text}."""
        res = self.call("gradereport_overview_get_course_grades", userid=self.userid)
        return {g["courseid"]: g.get("grade") or "-" for g in res["grades"]}

    def grade_items(self, courseid):
        res = self.call("gradereport_user_get_grade_items", courseid=courseid, userid=self.userid)
        return res["usergrades"][0]["gradeitems"] if res["usergrades"] else []

    # --- Kursinhalte -----------------------------------------------------

    def course_by_id(self, courseid):
        courses = self.call("core_course_get_courses_by_field", field="id", value=courseid)["courses"]
        if not courses:
            raise MoodleError(f"Kurs {courseid} nicht gefunden oder kein Zugriff.", "nocourse")
        return courses[0]

    def course_module(self, cmid):
        return self.call("core_course_get_course_module", cmid=cmid)["cm"]

    def course_contents(self, courseid):
        return self.call("core_course_get_contents", courseid=courseid)

    def forum_discussions(self, forumid):
        res = self.call("mod_forum_get_forum_discussions", forumid=forumid, sortorder=-1, page=0, perpage=30)
        return res["discussions"]

    def discussion_posts(self, discussionid):
        res = self.call("mod_forum_get_discussion_posts", discussionid=discussionid, sortby="created", sortdirection="ASC")
        return res["posts"]

    def assignments(self, courseid):
        res = self.call("mod_assign_get_assignments", courseids=[courseid])
        return {a["cmid"]: a for c in res["courses"] for a in c["assignments"]}

    def submission_status(self, assignid):
        return self.call("mod_assign_get_submission_status", assignid=assignid)

    def submission_state(self, assignid):
        attempt = self.submission_status(assignid).get("lastattempt") or {}
        sub = attempt.get("teamsubmission") or attempt.get("submission") or {}
        return state_label(sub.get("status"))

    # --- Dateien ---------------------------------------------------------

    def _authed(self, url):
        """Token anhängen – nur an https-URLs von Moodle selbst, alles andere bleibt unverändert."""
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc != urlsplit(SITE).netloc:
            return url
        if "/webservice/" not in url:
            url = url.replace("/pluginfile.php", "/webservice/pluginfile.php", 1)
        return url + ("&" if "?" in url else "?") + urlencode({"token": self.token})

    def fetch_text(self, fileurl):
        r = request(self._authed(fileurl))
        return r.read().decode(r.headers.get_content_charset() or "utf-8", "replace")

    def download(self, fileurl, target: Path, timemodified=0):
        """Lädt eine Datei in den Cache, falls sie dort fehlt oder veraltet ist."""
        if target.exists() and target.stat().st_mtime >= timemodified:
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        # Das Token nur an Moodle schicken, nie an fremde Server (Bilder in Beschreibungen)
        r = request(self._authed(fileurl), timeout=60)
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as f:
                head = chunk = r.read(1 << 16)
                while chunk:
                    f.write(chunk)
                    chunk = r.read(1 << 16)
            self._check_error(r, head)
            os.chmod(tmp, 0o644)
            os.replace(tmp, target)
        finally:
            Path(tmp).unlink(missing_ok=True)
        # Aus der alten Fassung gerenderte Vorschauen verwerfen
        shutil.rmtree(target.parent / f".{target.name}.seiten", ignore_errors=True)
        Path(f"{target}.tui.png").unlink(missing_ok=True)
        if timemodified:
            os.utime(target, (timemodified, timemodified))
        return target

    @staticmethod
    def _check_error(r, head):
        """Moodle meldet Dateifehler als JSON mit HTTP 200 – nicht als Datei speichern."""
        if "json" not in (r.headers.get_content_type() or ""):
            return
        try:
            data = json.loads(head)
        except ValueError:
            return
        if isinstance(data, dict) and "errorcode" in data and ("error" in data or "exception" in data):
            code = data.get("errorcode", "")
            cls = NotLoggedIn if code == "invalidtoken" else MoodleError
            raise cls(data.get("error") or data.get("message") or "Download-Fehler", code)

    def image(self, url):
        """Bild aus einer Beschreibung in den Cache laden; gibt den Pfad zurück."""
        name = url.split("?")[0].rsplit("/", 1)[-1]
        suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        target = CACHE_DIR / "img" / (hashlib.md5(url.encode()).hexdigest()[:16] + suffix[:6])
        return self.download(url, target)
