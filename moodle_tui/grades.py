"""Bewertungen als Text bzw. als Anzeige."""

from .util import Doc, fmt_time, html_to_text


def _rows(items):
    """(Name, Note, Zusatz, Rückmeldung) je sichtbarer Bewertung; die Kursgesamtnote zuletzt."""
    for it in sorted(items, key=lambda i: i.get("itemtype") == "course"):
        if it.get("gradeishidden"):
            continue
        total = it.get("itemtype") == "course"
        name = "Kurs gesamt" if total else html_to_text(it.get("itemname") or "Zwischensumme")
        grade = html_to_text(it.get("gradeformatted")) or "-"
        extra = []
        if it.get("grademax"):
            extra.append(f"von {it['grademax']:g}")
        percent = it.get("percentageformatted")
        if percent and percent != "-":
            extra.append(html_to_text(percent))
        if it.get("gradedategraded"):
            extra.append(fmt_time(it["gradedategraded"]))
        yield name, grade, " · ".join(extra), html_to_text(it.get("feedback"))


def grade_lines(items):
    out = []
    for name, grade, extra, feedback in _rows(items):
        out.append(f"{grade}\t{name}" + (f"  ({extra})" if extra else ""))
        if feedback:
            out.append("\t  " + feedback.replace("\n", "\n\t  "))
    return out


def grade_doc(course, items):
    doc = Doc().heading(html_to_text(course["shortname"])).gap()
    for name, grade, extra, feedback in _rows(items):
        doc.line((f"{grade}  ", "b"), (name, ""), (f"  {extra}", "d"))
        if feedback:
            doc.text(feedback, "i")
    if not items:
        doc.text("Keine Bewertungen.", "i")
    return doc
