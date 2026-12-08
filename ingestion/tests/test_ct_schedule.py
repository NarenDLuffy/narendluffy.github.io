from ingestion.ct_schedule import bullet_codes, comment_times, parse_time_plan
from ingestion.models import Meeting
from draft_tracker.sa_tdocs import file_code, folder_code

M = Meeting(id="ct-114", slug="ct-114", name="CT#114", type="regular", startDate="2026-12-07",
            endDate="2026-12-08", timezone="America/New_York", status="active", meetingNumber=114)
PLAN = """Meeting duration:
- From Monday, December 07 2026:\t09h00 EST
- Until Tuesday, December 08, 2026:\t17h30 EST
Joint session on 6G specification RAN, SA, CT on Tuesday, December 08, 2026: 12h30 – 13h30  EST
Time plan:
•\tDay 1: 
Monday, December 07, 2026:\t09h00 (EST) 
o\tCT WG status Reports and Workplan update
o\t21.7 Future Releases and time planning
•\tDay 2: 
Tuesday, December 08 2026: \t09h00 (EST) 
o\tBlock approval of Agenda Items 8, 9, 10
•\tClosing of CT#114: 
Deadlines:
•\t(3) Tdoc submission\t\tFri \t27.11.2026 22:30 UTC"""
DAYS = {"monday": "2026-12-07", "tuesday": "2026-12-08"}


def test_time_plan_gives_two_days_0900_to_1730_and_joint_session():
    days, blocks, joint, end, zone = parse_time_plan(PLAN, M)
    assert [(b["day"], b["start"]) for b in blocks] == [("2026-12-07", 540), ("2026-12-08", 540)]
    assert end == 17 * 60 + 30 and zone == "EST"
    assert (joint["day"], joint["start"], joint["end"]) == ("2026-12-08", 750, 810)
    assert blocks[0]["items"][-1] == "21.7 Future Releases and time planning"


def test_day_bullets_give_only_written_codes():
    assert bullet_codes("Block approval of Agenda Items 8, 9, 10") == ["8", "9", "10"]
    assert bullet_codes("21.7 Future Releases and time planning") == ["21.7"]
    assert bullet_codes("LS In & LS Out proposals") == []


def test_comment_times_from_real_rows():
    ai1, _ = comment_times("1", "", "IMPORTANT NOTE: \nRegistration will start at 08:00 (EST) on Monday.\nMeeting opens at 09:00 (EST)", DAYS)
    assert [(k, d, t) for k, d, t, _e, _p in ai1] == [("at", "2026-12-07", 480), ("at", "2026-12-07", 540)]
    j, _ = comment_times("22.7", "", "Company contributions on FS_6GSpecs have to be submitted to SA and will be handled in the join session RAN, SA, CT on Tuesday", DAYS)
    assert j[0][0] == "joint"
    close, _ = comment_times("24", "", "Meeting close when all documents are treated, or at the latest by 17h30 (CET) on Tuesday", DAYS)
    assert close[0][:3] == ("at", "2026-12-08", 1050)


def test_ranged_comment_time_is_own_block_and_missing_day_refuses():
    r, p = comment_times("9.1", "", "Treated Tuesday 14h00-15h00", DAYS)
    assert r[0][:4] == ("range", "2026-12-08", 840, 900) and not p
    _r, p = comment_times("9.1", "", "Treated 14h00-15h00", DAYS)
    assert p  # no readable day: refuse the publish, never guess


def test_version_numbers_are_not_times():
    r, p = comment_times("20.3", "", "moved from Agenda item 20.49\nComments in CP-263223 29.58", DAYS)
    assert r == [] and p == []


def test_ct_drafts_link_by_cp_tdoc_and_leading_agenda_code():
    assert file_code("CP-263202_rev1.docx", {"CP-263202": "20.3"}) == "20.3"
    assert folder_code("20.3 SEAL", {"20.3": "SEAL"}) == "20.3"


def test_deadlines_parsed_with_weekday_check():
    from ingestion.ct_schedule import parse_deadlines
    c = ("Time plan:\n•\tDay 1:\n\nDeadlines:\n•\t(3) Tdoc submission\t\t\nFri \t27.11.2026 22:30 UTC\n"
         "•\t(4) Cut-off date\nSun \t29.12.2026 24:00 UTC\n•\t(7) Revisions submission: \t\nMon\t07.12.2026 22:30 (EST)\n"
         "•\t(8) For the joint session Submission deadlines from SA apply\n")
    d = parse_deadlines(c)
    assert [x["number"] for x in d] == [3, 4, 7, 8]
    assert d[0]["label"] == "Tdoc submission" and d[0]["date"] == "2026-11-27" and d[0]["time"] == "22:30" and d[0]["zone"] == "UTC"
    assert "warning" in d[1] and "warning" not in d[0]
    assert d[2]["zone"] == "EST" and d[3]["date"] is None


def test_chair_notes_found_among_many_newer_delegate_tdocs(monkeypatch):
    import ingestion.ct_schedule as c
    import ingestion.live as live
    urls = [f"https://x/CT/Inbox/CP-26{n}.zip" for n in [3005, 3008, 3009, *range(3220, 3240)]]
    monkeypatch.setattr(c, "list_folder", lambda f: urls)
    tried = []
    monkeypatch.setattr(live, "download_to_temp", lambda u: tried.append(u) or None)
    from types import SimpleNamespace
    pm = SimpleNamespace(slug="ct-114", number=114, type="regular", start_date="2026-12-07",
                         end_date="2026-12-08", timezone="EST", city="Boston", country="US",
                         folder_url="https://x/CT_114/", group="CT")
    from datetime import date
    c.build_bundle(pm, today=date(2026, 12, 8))
    assert "https://x/CT/Inbox/CP-263005.zip" in tried
    assert not any("CP-2632" in u for u in tried)


def guide_file(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches
    p = Presentation()
    slide = p.slides.add_slide(p.slide_layouts[6])
    table = slide.shapes.add_table(4, 3, Inches(0), Inches(0), Inches(10), Inches(5)).table
    rows = [
        ["", "Before meeting", "During meeting"],
        ["Meeting schedule / agenda", "Agenda.csv and CT-263001.zip",
         "CT-263004.zip, then CT-263005.zip then CT-263006.zip in https://10.10.10.10/CT/CT/Inbox"],
        ["Draft minutes/notes", "Not available",
         "MCC’s notes: file CP-263099.zip CT Chair’s notes: files CT-263004.zip, then CT-263005.zip then CT-263006.zip"],
        ["Working Methods / Guidance specific to this group", "CP-263002.zip", "CP-263232.zip"],
    ]
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            table.cell(i, j).text = text
    path = tmp_path / "Readme_CT_114.pptx"
    p.save(path)
    return str(path)


def test_readme_actual_agenda_cells_exclude_guidance_and_mcc(tmp_path):
    from ingestion.ct_schedule import readme_tdocs
    assert readme_tdocs(guide_file(tmp_path)) == {"before": [263001], "during": [263004, 263005, 263006]}


def test_readme_phase_selection(monkeypatch, tmp_path):
    import ingestion.ct_schedule as c
    import ingestion.live as live
    path = guide_file(tmp_path)
    monkeypatch.setattr(live, "download_to_temp", lambda url: path)
    assert c.resolve_readme_tdocs("114", "https://x/CT_114/", "before") == {263001}
    assert c.resolve_readme_tdocs("114", "https://x/CT_114/", "week") == {263004, 263005, 263006}
    assert c.resolve_readme_tdocs("114", "https://x/CT_114/", "edge") == {263001, 263004, 263005, 263006}


def test_pipeline_downloads_only_pptx_referenced_tdocs(monkeypatch, tmp_path):
    from datetime import date
    from types import SimpleNamespace
    import ingestion.ct_schedule as c
    import ingestion.live as live
    guide = guide_file(tmp_path)
    urls = [f"https://x/CT/Inbox/CP-{n}.zip" for n in [263001, 263004, 263005, 263006, 263008, 263009, 263232]]
    monkeypatch.setattr(c, "list_folder", lambda f: urls)
    tried = []
    def download(url):
        if url.endswith(".pptx"):
            return guide
        tried.append(url)
        return None
    monkeypatch.setattr(live, "download_to_temp", download)
    pm = SimpleNamespace(slug="ct-114", number=114, type="regular", start_date="2026-12-07",
                         end_date="2026-12-08", timezone="EST", city="Boston", country="US",
                         folder_url="https://x/CT_114/", group="CT")
    c.build_bundle(pm, today=date(2026, 12, 8))
    assert tried == [f"https://x/CT/Inbox/CP-{n}.zip" for n in [263006, 263005, 263004]]


def test_readable_guide_without_references_never_guesses(monkeypatch, tmp_path):
    import pytest
    import ingestion.ct_schedule as c
    import ingestion.live as live
    from pptx import Presentation
    path = tmp_path / "empty.pptx"
    Presentation().save(path)
    monkeypatch.setattr(live, "download_to_temp", lambda url: str(path))
    with pytest.raises(ValueError, match="no agenda/chair-notes Tdocs"):
        c.resolve_readme_tdocs("114", None, "week")
