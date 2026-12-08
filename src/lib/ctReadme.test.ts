import { describe, expect, it } from "vitest";
import { strToU8, zipSync } from "fflate";
import { ctReadmeReferences, ctTdocAccept } from "./ctReadme";

function guide() {
  const rows = [
    ["", "Before meeting", "During meeting"],
    ["Meeting schedule / agenda", "Agenda.csv and CT-263001.zip", "CT-263004.zip, then CT-263005.zip then CT-263006.zip in https://10.10.10.10/CT/CT/Inbox"],
    ["Draft minutes/notes", "Not available", "MCC’s notes: file CP-263099.zip CT Chair’s notes: files CT-263004.zip, then CT-263005.zip then CT-263006.zip"],
    ["Working Methods / Guidance specific to this group", "CP-263002.zip", "CP-263232.zip"],
  ];
  const table = rows.map((row) => `<a:tr>${row.map((cell) => `<a:tc><a:txBody><a:p><a:r><a:t>${cell}</a:t></a:r></a:p></a:txBody></a:tc>`).join("")}</a:tr>`).join("");
  return zipSync({ "ppt/slides/slide1.xml": strToU8(`<a:tbl>${table}</a:tbl>`) });
}

describe("CT guide references", () => {
  it("reads the actual CT#114 agenda sequence by phase, not guidance or MCC documents", () => {
    expect(ctReadmeReferences(guide())).toEqual({ before: [263001], during: [263004, 263005, 263006] });
  });
  it("accepts only referenced CT/CP Tdocs, including numbers outside the old numeric heuristic", () => {
    expect(ctTdocAccept("CP-263005.zip", [263004, 263005, 263006])).toBe(true);
    expect(ctTdocAccept("CT-263006.zip", [263004, 263005, 263006])).toBe(true);
    expect(ctTdocAccept("CP-263232.zip", [263004, 263005, 263006])).toBe(false);
    expect(ctTdocAccept("CP-263008.zip", [263004, 263005, 263006])).toBe(false);
    expect(ctTdocAccept("CP-263232.zip", [263232])).toBe(true);
  });
  it("restricts absent-guide fallback to the agenda family and refuses an empty reference list", () => {
    expect(ctTdocAccept("CP-263005.zip", null)).toBe(true);
    expect(ctTdocAccept("CP-263232.zip", null)).toBe(false);
    expect(ctTdocAccept("CP-263005.zip", [])).toBe(false);
  });
});