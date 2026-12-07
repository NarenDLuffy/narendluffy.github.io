"""Entry point for the draft-watch workflow.

    python -m draft_tracker.update_drafts [--all] [--hash]

Meetings come from the existing discovery output (`public/data/meetings.json`),
so a brand new RAN1 meeting is tracked with no code change. Polling is
adaptive: active meetings are always scanned, upcoming meetings are scanned so
their tree is baselined before the week starts, and completed meetings keep
their archived index without being polled again.
"""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .notifier import group_events
import ingestion.remote_ftp as remote_ftp
from ingestion import health

from .public_source import Public3GPPDraftSource
from .remote_ftp_source import RemoteFtpDraftSource
from .state_store import load_previous, save_index
from .tracker import ScanConfig, scan_meeting

DATA_DIR = Path("public/data")
MEETINGS_DIR = DATA_DIR / "meetings"
UPCOMING_WINDOW_DAYS = 21
SYNC_DRAFTS_ROOT = "https://www.3gpp.org/ftp/Meetings_3GPP_SYNC/RAN1/Inbox/drafts/"


def _load_meetings() -> list[dict]:
    path = DATA_DIR / "meetings.json"
    if not path.exists():
        return []
    return json.loads(path.read_text()).get("meetings", [])


def _agenda_codes(slug: str) -> dict[str, str]:
    path = MEETINGS_DIR / slug / "agenda.json"
    if not path.exists():
        return {}
    try:
        return {row["code"]: row.get("title", "") for row in json.loads(path.read_text())}
    except (json.JSONDecodeError, KeyError, TypeError):
        return {}


def _ran2_resolver(slug: str):
    from ingestion.ran2_topics import folder_topic, resolve_topic

    codes = _agenda_codes(slug)
    return lambda name: resolve_topic(folder_topic(name), codes)


def _ran3_resolver(slug: str):
    """RAN3: a "CB # n_Name" folder belongs to its comeback's agenda item."""
    from ingestion.ran3_comebacks import match_folder

    path = MEETINGS_DIR / slug / "comebacks.json"
    try:
        rows = json.loads(path.read_text()) if path.exists() else []
    except json.JSONDecodeError:
        rows = []

    def resolve(name: str):
        hit = match_folder(name, rows)
        return hit.get("agendaCode") if hit else None

    return resolve


def _ran4_resolver(slug: str):
    """RAN4: "[121][201] NR_RRM_Ph6" -> the first agenda item of topic 201 (topics.json)."""
    from draft_tracker.agenda_mapper import RAN4_TOPIC_RE

    path = MEETINGS_DIR / slug / "topics.json"
    try:
        topics = json.loads(path.read_text()) if path.exists() else {}
    except json.JSONDecodeError:
        topics = {}

    def resolve(name: str):
        m = RAN4_TOPIC_RE.match(name)
        codes = topics.get(m.group(1).upper(), []) if m else []
        return codes[0] if codes else None

    resolve.topic_first = True  # type: ignore[attr-defined]
    return resolve


def _sa_resolver(slug: str, group: str):
    """SA1/SA2: files by tdoc number (TDoc_List xlsx in Docs/), folders by work-item acronym."""
    from draft_tracker.sa_tdocs import make_resolver, parse_tdoc_list

    tdocs: dict[str, str] = {}
    folder = _meeting_folder(slug)
    number = slug.split("-")[1] if "-" in slug else ""
    if folder and number:
        try:
            from ingestion.http_cache import cached_get

            body = cached_get(f"{folder}Docs/TDoc_List_Meeting_{group}%23{number}.xlsx", timeout=60)
            if body:
                tdocs = parse_tdoc_list(body)
        except Exception as exc:  # noqa: BLE001 - no tdoc list yet: folders only
            print(f"{slug}: tdoc list unavailable: {exc}")
    print(f"{slug}: {len(tdocs)} tdocs with agenda items")
    return make_resolver(_agenda_codes(slug), tdocs)


def _meeting_folder(slug: str) -> str | None:
    path = MEETINGS_DIR / slug / "meeting.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return None
    sources = data.get("sources") or {}
    return sources.get("meetingFolder")


def should_scan(meeting: dict, scan_all: bool) -> bool:
    """Adaptive polling: never keep hammering old meetings."""
    if scan_all:
        return True
    status = meeting.get("status")
    if status == "active":
        return True
    if status == "upcoming":
        try:
            start = date.fromisoformat(meeting["startDate"])
        except (KeyError, ValueError):
            return False
        return start - date.today() <= timedelta(days=UPCOMING_WINDOW_DAYS)
    # Completed meetings: scan once more only if never baselined (archive it).
    return load_previous(meeting["slug"]) is None and _recently_completed(meeting)


def _recently_completed(meeting: dict) -> bool:
    try:
        end = date.fromisoformat(meeting["endDate"])
    except (KeyError, ValueError):
        return False
    return date.today() - end <= timedelta(days=30)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="scan every known meeting")
    ap.add_argument("--hash", action="store_true", help="download FL summaries to fingerprint")
    ap.add_argument("--slug", help="scan a single meeting slug")
    args = ap.parse_args()

    meetings = _load_meetings()
    if args.slug:
        meetings = [m for m in meetings if m.get("slug") == args.slug]

    scanned = 0
    for meeting in meetings:
        slug = meeting.get("slug")
        if not slug or not should_scan(meeting, args.all or bool(args.slug)):
            continue
        folder = _meeting_folder(slug)
        # During the active meeting the sync Inbox is the current source of
        # truth. The per-meeting archive can lag by hours and was leaving the
        # UI at 136 files while the sync drafts tree already held thousands.
        # Keep archive discovery for non-active meetings so their snapshots do
        # not accidentally inherit files from the current meeting.
        # One rule, shared with the timetable (remote_ftp.meeting_phase): on
        # meeting days Meetings Sync is the only source; on the day after
        # this job keeps the meeting folder and the app adds Meetings Sync on
        # top (without hiding anything); otherwise the meeting folder only.
        phase = remote_ftp.meeting_phase(meeting.get("startDate"), meeting.get("endDate"))
        from ingestion.groups import group_for

        wg = group_for(slug)
        sync_root = SYNC_DRAFTS_ROOT if wg.key == "RAN1" else f"{wg.sync_root}Inbox/Drafts/"
        live_root = sync_root if phase == "week" else None
        source = Public3GPPDraftSource(folder, drafts_root_url=live_root)
        # The remote meeting FTP mirrors the venue server and is upstream of
        # the sync folder, so it wins whenever a delegate entered its host and
        # it answers during the meeting week.
        ftp_root = remote_ftp.remote_root(
            meeting.get("id", slug), meeting.get("startDate"), meeting.get("endDate")
        )
        if ftp_root:
            ftp_source = RemoteFtpDraftSource(ftp_root)
            if ftp_source.discover_drafts_root():
                print(f"{slug}: using remote meeting FTP {ftp_root}")
                source = ftp_source
        previous = load_previous(slug)
        index = scan_meeting(
            meeting_id=meeting.get("id", slug),
            source=source,
            agenda_codes=_agenda_codes(slug),
            previous=previous,
            topic_resolver=(
                _ran2_resolver(slug) if wg.key == "RAN2"
                else _ran3_resolver(slug) if wg.key == "RAN3"
                else _ran4_resolver(slug) if wg.key == "RAN4"
                else _sa_resolver(slug, wg.key) if wg.key in ("SA1", "SA2", "CT") else None
            ),
            monitoring=meeting.get("status") != "completed",
            config=ScanConfig(hash_files=args.hash),
        )
        payload = index.to_json()
        fresh_ids = set(index.newEventIds)
        payload["notifications"] = group_events([e for e in index.events if e.id in fresh_ids])
        save_index(slug, payload)
        scanned += 1
        fresh = len(index.newEventIds)
        print(
            f"{slug}: {index.scanState}, {len(index.artifacts)} artifacts, "
            f"{len(index.folders)} folders, {fresh} new event(s)"
        )
        # Health record: what this scan achieved, and what it could not (health.py).
        health.record(
            slug,
            drafts=health.drafts_section(
                payload,
                source_label=(
                    "remote meeting FTP"
                    if ftp_root and live_root == ftp_root
                    else "3GPP sync mirror"
                ),
            ),
            remote=remote_ftp.snapshot(meeting.get("id", slug)),
        )

    if scanned == 0:
        print("no meeting currently requires a draft scan")
    print(f"scanned {scanned} meeting(s) at {datetime.now(timezone.utc).isoformat()}Z")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
