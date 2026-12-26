"""Fristen als iCalendar (RFC 5545)."""

import html
import time

from .util import html_to_text


def _escape(text):
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line):
    """Zeilen auf höchstens 75 Bytes umbrechen, ohne Zeichen zu zerschneiden."""
    out, cur, size = [], "", 0
    for c in line:
        n = len(c.encode())
        if size + n > 75:
            out.append(cur)
            cur, size = " ", 1
        cur += c
        size += n
    return "\r\n".join(out + [cur])


def _stamp(ts):
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(ts))


def to_ics(events, now=None):
    now = now or time.time()
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//moodle-tui//DE", "CALSCALE:GREGORIAN"]
    for ev in events:
        course = html.unescape((ev.get("course") or {}).get("shortname", ""))
        name = html.unescape(ev["name"])
        lines += ["BEGIN:VEVENT", f"UID:moodle-{ev.get('id', ev['timesort'])}@moodle-tui", f"DTSTAMP:{_stamp(now)}",
                  f"DTSTART:{_stamp(ev['timesort'])}",
                  "SUMMARY:" + _escape(f"{course}: {name}" if course else name)]
        desc = html_to_text(ev.get("description"))
        if desc:
            lines.append("DESCRIPTION:" + _escape(desc[:1000]))
        if ev.get("url"):
            lines.append(f"URL:{ev['url']}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "".join(_fold(line) + "\r\n" for line in lines)
