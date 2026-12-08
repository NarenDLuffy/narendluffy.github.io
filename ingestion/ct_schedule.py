"""CT Plenary (TSG CT) schedule from the CT chair's notes DOCX.

* Source: the chair's notes zip referenced by Readme_CT_<meeting>.pptx in Meetings
  Sync CT/Inbox during the meeting, or the meeting's own Docs/Inbox before it.
  Each zip holds "-inter" and "-local" copies; "-inter" is read. The newest
  (highest CP number) file holding the notes table wins.
* The notes are one big table: AI, Tdoc, Type, Title, Source, Rel, Work Item,
  Result, Comments. The row Type "agenda" + Title "Proposed Agenda" carries the
  time plan in Comments: "Day N:" + weekday date + "09h00", bullets below; the
  "Until …: 17h30" line ends each day; a "Joint session … 12h30 – 13h30" line.
* EVERY row's Comments is also read: a written time range on a stated/implied
  day becomes its own block (carved out of that day's block, never invented); a
  reference to the joint session puts that item into the joint block; a single
  time ("by 17h30 on Tuesday") adds the item and its time as a note to the day.
  A time with no readable day goes to PROBLEMS and refuses the publish.
* Agenda items: rows without a Tdoc are headings (code + title).
Shared rules (ingestion/AGENTS.md): active Word text only, never invent times.
"""

from __future__ import annotations

import re
import zipfile
from datetime import date, datetime, timedelta, timezone

import ingestion.remote_ftp as remote_ftp

from .docx_active_text import active_element_text
from .meeting_discovery import compute_status
from .models import (
    AgendaItem,
    AgendaSlot,
    IngestStatus,
    Meeting,
    MeetingSourceFolders,
    Room,
    ScheduleBundle,
    ScheduleSource,
    Session,
    SessionSourceRef,
)
from .portal import PortalMeeting, list_folder
from .ran2_schedule import PROBLEMS, WEEKDAYS, _iso, _key
from .ran3_schedule import _fmt, _room, _source, overlap_problems

SYNC_INBOX = "https://www.3gpp.org/ftp/Meetings_3GPP_SYNC/CT/Inbox/"
TIME = r"(?<![\d.])([01]?\d|2[0-3])[h:]([0-5]\d)(?![\d.])"
TIME_RE = re.compile(TIME)
RANGE_RE = re.compile(TIME + r"\s*(?:\([A-Z]{2,4}\)\s*)?[–—~-]\s*" + TIME)
ZONE_RE = re.compile(r"\b(EST|EDT|CET|CEST|UTC|GMT|JST|KST|CST|PST|PDT)\b")
DAY_RE = re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.I)
JOINT_RE = re.compile(r"\bjoin(?:t)?\s+session\b", re.I)
CODE_LIST_RE = re.compile(r"Agenda\s+Items?\s+((?:\d+(?:\.\d+)*\s*(?:,|and|&)?\s*)+)", re.I)
LEAD_CODE_RE = re.compile(r"^(\d+(?:\.\d+)+|\d+)\s+\S")
CP_RE = re.compile(r"(?:CP|CT)-(\d{6,7})\.zip$", re.I)
TDOC_REF_RE = re.compile(r"\b(?:CT|CP)[-\s]+(\d{6,7})\b", re.I)
SYNC_ROOT = SYNC_INBOX.removesuffix("Inbox/")


def readme_tdocs(path: str) -> dict[str, list[int]]:
    """Read only schedule/agenda and CT chair-notes cells, separated by phase."""
    from pptx import Presentation

    refs: dict[str, list[int]] = {"before": [], "during": []}
    for slide in Presentation(path).slides:
        for shape in slide.shapes:
            if not shape.has_table:
                continue
            rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
            columns: dict[str, int] = {}
            for row in rows:
                for index, value in enumerate(row):
                    if re.search(r"\bbefore\s+meeting\b", value, re.I):
                        columns["before"] = index
                    if re.search(r"\bduring\s+meeting\b", value, re.I):
                        columns["during"] = index
                if not row:
                    continue
                schedule = bool(re.search(r"meeting\s+schedule\s*/\s*agenda", row[0], re.I))
                notes = bool(re.search(r"draft\s+minutes\s*/\s*notes", row[0], re.I))
                if not schedule and not notes:
                    continue
                for phase, index in columns.items():
                    if index >= len(row):
                        continue
                    body = row[index]
                    if notes:
                        chair = re.search(r"CT\s+Chair[’']?s\s+notes\s*:", body, re.I)
                        if not chair:
                            continue
                        body = body[chair.end():]
                    refs[phase].extend(int(m.group(1)) for m in TDOC_REF_RE.finditer(body))
    return {phase: list(dict.fromkeys(nums)) for phase, nums in refs.items()}


def resolve_readme_tdocs(number: str, folder: str | None, phase: str) -> set[int] | None:
    """None means unavailable; an unreadable guide never permits guessed Tdocs."""
    from .live import download_to_temp

    roots = [SYNC_ROOT, *([folder] if folder else [])]
    if phase not in ("week", "edge"):
        roots.reverse()
    for root in dict.fromkeys(roots):
        url = f"{root}Readme_CT_{number}.pptx"
        path = download_to_temp(url)
        if path is None:
            continue
        refs = readme_tdocs(path)
        keys = ["during"] if phase == "week" else ["before", "during"] if phase == "edge" else ["before"]
        selected = {n for key in keys for n in refs[key]}
        if not selected:
            raise ValueError(f"CT guide {url}: no agenda/chair-notes Tdocs for phase {phase}")
        print(f"  CT guide {url}: {sorted(selected)}")
        return selected
    print("  CT guide unavailable: falling back to agenda-family Tdocs only")
    return None


def _m(h: str, mm: str) -> int:
    return int(h) * 60 + int(mm)


def bullet_codes(line: str) -> list[str]:
    """ "Block approval of Agenda Items 8, 9, 10" -> [8, 9, 10]; "21.7 Future Releases" -> [21.7]."""
    m = CODE_LIST_RE.search(line)
    if m:
        return re.findall(r"\d+(?:\.\d+)*", m.group(1))
    m = LEAD_CODE_RE.match(line)
    return [m.group(1)] if m else []


def _day_of(text: str, days: dict[str, str]) -> str | None:
    m = DAY_RE.search(text)
    return days.get(m.group(1).lower()) if m else None


def parse_time_plan(comment: str, meeting: Meeting):
    """Proposed Agenda comment -> (days {weekday: iso}, day blocks, joint window, end, zone)."""
    days: dict[str, str] = {}
    d = date.fromisoformat(meeting.startDate)
    while d <= date.fromisoformat(meeting.endDate):
        days[WEEKDAYS[d.weekday()]] = d.isoformat()
        d += timedelta(days=1)
    lines = [l.strip() for l in comment.splitlines()]
    end = None
    for l in lines:
        if re.match(r"-?\s*until\b", l, re.I) and (t := TIME_RE.search(l)):
            end = _m(*t.groups())
            break
    zone = next((z.group(1) for l in lines if (z := ZONE_RE.search(l))), None)
    blocks: list[dict] = []
    cur = None
    for i, l in enumerate(lines):
        body = re.sub(r"^[•o\-\u2022]+\s*", "", l).strip()
        if re.match(r"day\s*\d+\s*:", body, re.I):
            nxt = " ".join(lines[i:i + 2])
            day, t = _day_of(nxt, days), TIME_RE.search(nxt)
            cur = {"day": day, "start": _m(*t.groups()) if t else None, "items": [], "label": body.rstrip(":")}
            blocks.append(cur)
            continue
        if cur is None:
            continue
        if l.startswith("•") and not re.match(r"•\s*day", l, re.I):
            cur = None  # "• Closing of …" ends the day list
            continue
        if re.match(r"^o\s", l) and body:
            cur["items"].append(body)
    joint = None
    for l in lines:
        if JOINT_RE.search(l) and (r := RANGE_RE.search(l)):
            g = r.groups()
            joint = {"day": _day_of(l, days), "start": _m(g[0], g[1]), "end": _m(g[2], g[3]),
                     "title": re.split(r"\s+on\s+(?=monday|tuesday|wednesday|thursday|friday)", l, maxsplit=1, flags=re.I)[0].strip()}
            break
    return days, blocks, joint, end, zone


def comment_times(code: str, title: str, comment: str, days: dict[str, str]):
    """One row's Comments -> [("range", day, s, e, phrase) | ("joint", …) | ("at", day, t, None, phrase)], problems."""
    out, problems = [], []
    whole_day = _day_of(comment, days)
    for raw in comment.splitlines():
        l = raw.strip()
        if not l:
            continue
        day = _day_of(l, days) or whole_day
        r = RANGE_RE.search(l)
        if JOINT_RE.search(l) and not r:
            out.append(("joint", day, None, None, l))
            continue
        if r:
            g = r.groups()
            if day is None:
                problems.append(f"AI {code} comment: time {r.group(0)!r} has no readable day")
                continue
            out.append(("range", day, _m(g[0], g[1]), _m(g[2], g[3]), l))
            continue
        t = TIME_RE.search(l)
        if t and re.search(r"\bat\b|\bby\b|\bfrom\b|\bstart|\bopen|\bclose|\(", l, re.I):
            if day is None:
                problems.append(f"AI {code} comment: time {t.group(0)!r} has no readable day")
                continue
            out.append(("at", day, _m(*t.groups()), None, l))
    return out, problems


WD = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
DL_HEAD = re.compile(r"^[•o\-\s]*(?:\((\d+)\)\s*)?(.+?)\s*:?\s*$")
DL_WHEN = re.compile(r"^\W*(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\w*\.?\s+(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})\s*\(?([A-Z]{2,4})?\)?", re.I)


def parse_deadlines(comment: str) -> list[dict]:
    """The "Deadlines:" list in the Proposed Agenda comment, kept as written.

    Each entry: label, date (ISO), time, zone, weekday as written, and a
    warning when the written weekday doesn't match the date (chair typos)."""
    m = re.search(r"^\s*Deadlines\s*:", comment, re.I | re.M)
    if not m:
        return []
    lines = [l.strip() for l in comment[m.end():].splitlines() if l.strip()]
    out, pending = [], None
    for l in lines:
        w = DL_WHEN.match(l)
        if w and pending is not None:
            wd, d, mo, y, hh, mm, zone = w.groups()
            warn = None
            try:
                iso = date(int(y), int(mo), int(d))
                if iso.weekday() != WD[wd[:3].lower()]:
                    warn = f"Notes say {wd[:3]} but {iso.strftime('%d.%m.%Y')} is a {iso.strftime('%a')}"
                iso_s = iso.isoformat()
            except ValueError:
                iso_s, warn = None, f"Unreadable date {d}.{mo}.{y}"
            out.append({**pending, "date": iso_s, "time": f"{int(hh):02d}:{mm}", "zone": (zone or "").upper() or None,
                        "asWritten": l.lstrip("•\t "), **({"warning": warn} if warn else {})})
            pending = None
            continue
        if pending is not None:  # a label with no date line (e.g. "SA deadlines apply")
            out.append({**pending, "date": None, "time": None, "zone": None})
        h = DL_HEAD.match(l)
        if not h or (not h.group(1) and out and re.match(r"^[A-Z][a-z]+:$", l)):
            break
        pending = {"number": int(h.group(1)) if h.group(1) else None, "label": h.group(2).strip().rstrip(":").strip()}
    if pending is not None:
        out.append({**pending, "date": None, "time": None, "zone": None})
    return out


def _session(meeting, room, day, s, e, topic, items, codes, source, cell, note=None) -> Session:
    return Session(
        sessionId=f"{meeting.id}-{_key(day, room.roomId, _fmt(s), topic)}", meetingId=meeting.id,
        date=day, day=WEEKDAYS[date.fromisoformat(day).weekday()].capitalize(),
        startTime=_fmt(s), endTime=_fmt(e), roomId=room.roomId, roomName=room.roomName,
        topic=topic[:160], topicKey=_key(topic.lower())[:8], agendaItems=list(dict.fromkeys(codes)),
        agendaBreakdown=[AgendaSlot(code=c, label=topic) for c in dict.fromkeys(codes)],
        mode="online", note=note or None, topics=[i for i in items if i],
        sources=[SessionSourceRef(sourceId=source.sourceId, contributed=list(dict.fromkeys(codes)), cell=cell)],
        derivation="ct-chair-notes",
    )


def notes_table(doc):
    for t in doc.tables:
        head = [active_element_text(c._tc).strip().lower() for c in t.rows[0].cells]
        if "comments" in head and "type" in head and "title" in head:
            return t, head
    return None, None


DEADLINES: dict[str, list[dict]] = {}


def parse_chair_notes(path: str, meeting: Meeting, source: ScheduleSource):
    import docx

    doc = docx.Document(path)
    table, head = notes_table(doc)
    if table is None:
        return [], [], [], ["chair notes: no notes table found"]
    col = {k: head.index(k) for k in ("ai", "type", "title", "comments") if k in head}
    tdoc_col = next((i for i, h in enumerate(head) if h.startswith("cp-")), 1)
    rows = []
    for r in table.rows[1:]:
        cells = [active_element_text(c._tc).strip() for c in r.cells]
        get = lambda k: cells[col[k]] if k in col and col[k] < len(cells) else ""  # noqa: E731
        rows.append({"ai": get("ai"), "tdoc": cells[tdoc_col] if tdoc_col < len(cells) else "",
                     "type": get("type").lower(), "title": get("title"), "comments": get("comments")})
    agenda: list[AgendaItem] = []
    seen: set[str] = set()
    for r in rows:
        if not r["tdoc"] and re.fullmatch(r"\d+(?:\.\d+)*", r["ai"]) and r["ai"] not in seen:
            seen.add(r["ai"])
            agenda.append(AgendaItem(code=r["ai"], meetingId=meeting.id, title=r["title"],
                                     parent=r["ai"].rsplit(".", 1)[0] if "." in r["ai"] else None,
                                     topicKey=_key(r["title"].lower())[:8],
                                     comment=r["comments"].strip() or None))
    plan = next((r for r in rows if r["type"] == "agenda" and r["title"].lower().startswith("proposed agenda")), None)
    if plan is None:
        return [], [], agenda, ["chair notes: no 'Proposed Agenda' row"]
    days, blocks, joint, end, zone = parse_time_plan(plan["comments"], meeting)
    DEADLINES[meeting.id] = parse_deadlines(plan["comments"])
    problems: list[str] = []
    main = _room(meeting, "Main", "CT Plenary", 0, main=True)
    # Per-item times from every other row's Comments.
    carve: list[tuple[str, int, int, str, list[str], str]] = []  # day, s, e, topic, codes, phrase
    day_notes: dict[str, list[tuple[str, str]]] = {}
    joint_codes: list[str] = []
    for r in rows:
        if r is plan or not r["comments"] or not re.fullmatch(r"\d+(?:\.\d+)*", r["ai"]):
            continue
        hits, probs = comment_times(r["ai"], r["title"], r["comments"], days)
        problems += probs
        for kind, day, s, e, phrase in hits:
            z = ZONE_RE.search(phrase)
            note = phrase + (f" — comment says {z.group(1)}, meeting times are {zone}" if z and zone and z.group(1) != zone else "")
            if kind == "joint" or (kind == "range" and joint and (day, s, e) == (joint["day"], joint["start"], joint["end"])):
                joint_codes.append(r["ai"])
            elif kind == "range":
                carve.append((day, s, e, f"{r['ai']} {r['title']}".strip(), [r["ai"]], note))
            else:
                day_notes.setdefault(day, []).append((r["ai"], f"AI {r['ai']}: {note}"))
    if joint and joint["day"]:
        carve.append((joint["day"], joint["start"], joint["end"], joint["title"], joint_codes, ""))
    sessions: list[Session] = []
    for i, b in enumerate(blocks):
        if not b["day"] or b["start"] is None or end is None:
            problems.append(f"time plan: {b['label']!r} has no readable day/start, or no end time")
            continue
        codes = [c for it in b["items"] for c in bullet_codes(it)] + [c for c, _ in day_notes.get(b["day"], [])]
        notes = [n for _, n in day_notes.get(b["day"], [])]
        pieces, s = [], b["start"]
        for d, cs, ce, *_ in sorted(x for x in carve if x[0] == b["day"]):
            if cs > s:
                pieces.append((s, min(cs, end)))
            s = max(s, ce)
        if s < end:
            pieces.append((s, end))
        for ps, pe in pieces:
            sessions.append(_session(meeting, main, b["day"], ps, pe, f"CT plenary — {b['label']}", b["items"],
                                     codes, source, f"{source.fileName}|plan|{b['day']}|{_fmt(ps)}", " · ".join(notes) or None))
    for d, s, e, topic, codes, note in carve:
        sessions.append(_session(meeting, main, d, s, e, topic, [], codes, source,
                                 f"{source.fileName}|comment|{d}|{_fmt(s)}", note or None))
    return [main], sessions, agenda, problems


def _notes_docx(path: str) -> str | None:
    if path.lower().endswith(".docx") or not zipfile.is_zipfile(path):
        return path
    with zipfile.ZipFile(path) as z:
        names = sorted((n for n in z.namelist() if n.lower().endswith(".docx")),
                       key=lambda n: ("-inter" not in n.lower(), n))
        if not names:
            return None
        out = path + ".docx"
        with open(out, "wb") as f:
            f.write(z.read(names[0]))
        return out


def candidate_folders(meeting_folder: str | None, phase: str) -> list[str]:
    own = [meeting_folder + "Inbox/", meeting_folder + "Docs/"] if meeting_folder else []
    if phase == "week":
        return [SYNC_INBOX]
    return [SYNC_INBOX, *own] if phase == "edge" else own


def belongs(comment: str, meeting: Meeting) -> bool:
    """The Proposed Agenda comment names the meeting's first day — Sync's old files never pass."""
    d = date.fromisoformat(meeting.startDate)
    return bool(re.search(rf"{d.strftime('%B')}\s+0?{d.day}\b[, ]+{d.year}", comment, re.I))


def build_bundle(pm: PortalMeeting, *, today: date | None = None, max_tries: int = 8) -> ScheduleBundle:
    from urllib.parse import unquote

    from .live import download_to_temp

    now = datetime.now(timezone.utc)
    folder = pm.folder_url
    meeting = Meeting(
        id=pm.slug, slug=pm.slug, name=f"CT#{pm.number}", type=pm.type,  # type: ignore[arg-type]
        startDate=pm.start_date, endDate=pm.end_date, timezone=pm.timezone,
        status=compute_status(pm.start_date, pm.end_date),  # type: ignore[arg-type]
        meetingNumber=pm.number, city=pm.city, country=pm.country,
        sources=MeetingSourceFolders(meetingFolder=folder, inbox=f"{folder}Inbox/" if folder else None,
                                     agenda=f"{folder}Agenda/" if folder else None),
        lastIngestedAt=_iso(now), workingGroup="CT",
    )
    phase = remote_ftp.meeting_phase(pm.start_date, pm.end_date, today)
    guide_problems: list[str] = []
    try:
        referenced = resolve_readme_tdocs(str(pm.number), folder, phase)
    except Exception as exc:  # noqa: BLE001
        referenced = set()
        guide_problems.append(f"CT Readme: {exc}")
    hits: list[tuple[int, str]] = []
    for f in candidate_folders(folder, phase):
        try:
            for u in list_folder(f):
                m = CP_RE.search(unquote(u))
                if m:
                    hits.append((int(m.group(1)), u))
        except Exception as exc:  # noqa: BLE001
            print(f"  {f}: {exc}")
    nums = sorted({n for n, _ in hits})
    # A readable guide is authoritative; the numeric fallback is only for an absent guide.
    low = referenced if referenced is not None else {n for n in nums if n % 10000 // 100 == 30}
    ordered = sorted({(n, u) for n, u in hits if n in low}, reverse=True)
    rooms: list[Room] = []
    sessions: list[Session] = []
    agenda: list[AgendaItem] = []
    sources: list[ScheduleSource] = []
    problems: list[str] = []
    used = None
    for _n, url in ordered[:max_tries]:
        raw = download_to_temp(url)
        path = _notes_docx(raw) if raw else None
        if not path:
            continue
        try:
            import docx

            table, _h = notes_table(docx.Document(path))
        except Exception:  # noqa: BLE001
            continue
        if table is None or not belongs(active_element_text(table._tbl), meeting):
            continue
        src = _source(meeting, url, path, "CT chair notes", "main_schedule", now)
        rooms, sessions, agenda, problems = parse_chair_notes(path, meeting, src)
        sources.append(src)
        used = url
        break
    print(f"  {meeting.name}: phase {phase}; chair notes {used or 'none'}")
    problems += guide_problems + overlap_problems(sessions)
    PROBLEMS[meeting.id] = problems
    sessions.sort(key=lambda s: (s.date, s.startTime, s.roomId))
    meeting.schedulePublished = bool(sessions)
    return ScheduleBundle(
        generatedAt=_iso(now), meeting=meeting, rooms=rooms, sessions=sessions,
        agendaItems=agenda, sources=sources, deadlines=DEADLINES.get(meeting.id) if used else None,
        ingest=IngestStatus(state="ok", lastSuccessfulAt=_iso(now), lastAttemptAt=_iso(now),
                            message=None if sessions else "No CT chair notes published yet."),
    )
