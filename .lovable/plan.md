# Add CT Plenary schedule

## What I found
- **Readme slides (CT#114):** before the meeting the source is the meeting's own folder (`tsg_ct/TSG_CT/CT_114_Boston-2026-12/`), with the agenda in CP-263001. During the meeting, chair notes are released one after another in `Meetings_3GPP_SYNC/CT/Inbox` (CP-263004, then 263005, then 263006). This matches the before/during folder rule the app already uses.
- **Chair-notes DOCX:** one large table (AI, Tdoc, Type, Title, Source, Rel, Work Item, Result, Comments). The row with Type "agenda" and Title "Proposed Agenda" has the time plan in its Comments:
  - Monday 09:00 EST and Tuesday 09:00 EST, each followed by a bullet list of topics
  - Opening Monday 09:00; closing Tuesday about 17:30 EST
  - Joint 6G session (RAN/SA/CT) on Tuesday 12:30–13:30 EST
- **Not in the source:** times for each topic and lunch or coffee breaks. Following the "never invent times" rule, each day becomes one main-room block from 09:00 to 17:30, with its topic list in that order and no made-up times. The joint session gets its own block from 12:30 to 13:30.
- **Agenda items:** the table's AI column (2, 4, 7, 20.3, 20.60 …), with titles from the heading rows. The Day 2 line "Block approval of Agenda Items 8–18" links to those codes.
- **Drafts:** `CT/Inbox/Drafts` is empty right now. The plan is to link folders by agenda code in the folder name, then by Tdoc number (CP-26xxxx → its row's AI), then by work-item acronym. This reuses the SA matcher.

## What gets built
1. A new CT Plenary reader that picks the newest chair-notes file (highest CP number, `-inter` version preferred over `-local`). It reads the Proposed Agenda comments to get the day/time blocks, the joint session and the time zone, and the table to get agenda items and titles.
2. "CT Plenary" added to the group dropdown, with meeting discovery from the TSG_CT folders and a meeting-week switch to Meetings Sync CT/Inbox.
3. Drafts links for CT using the matching order above.
4. A Help page section and colleague pointers for CT.
5. Tests: the time-plan parser gives Mon/Tue blocks from 09:00 to 17:30 and the joint session from 12:30 to 13:30; Tdoc→agenda linking works; no invented sub-times; comment times for AI 1, 22.7 and 24 are read from the real row text.
6. Build CT#114 from the real CP-263005 file and check it in the browser.

## Times from the Comments column (every agenda row is read)
Each day stays one block. Every row's Comments cell is also searched for a written time or day, and that time is attached to its agenda item. In CP-263005 this finds:
- **AI 1:** registration from 08:00 Monday, meeting opens at 09:00 EST.
- **AI 22.7 (6G / FS_6GSpecs):** handled in the joint RAN/SA/CT session, Tuesday 12:30–13:30. The joint block gets code 22.7.
- **AI 24:** closes when all documents are handled, Tuesday 17:30 at the latest. The comment says "CET", but every other time is EST, so the app uses EST and flags the mismatch on Verify data.
An item with its own written time becomes its own block inside the day, and that time wins over the day list. A comment with an unreadable time or day blocks the publish and is never skipped silently. Each new chair-notes revision is read again, so times the chair adds later show up automatically.

## Technical details
- New `ingestion/ct_schedule.py` modelled on `ranp_schedule.py`; register it in `groups.py`, the schedule workflows (data-refresh group) and frontend group config.
- EST maps to America/New_York through meetingTimeZone().
- Drafts matching extends `draft_tracker/sa_tdocs.py` with a CP prefix and a Tdoc→AI map built from the chair table.
