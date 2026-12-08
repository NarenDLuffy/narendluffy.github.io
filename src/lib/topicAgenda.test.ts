import { describe, expect, it } from "vitest";
import { topicAgendaItems } from "./topicAgenda";

const items = [
  { code: "7", meetingId: "m", title: "Identification of other technical items for early consideration" },
  { code: "19.1", meetingId: "m", title: "Rel-19 Exception sheets or other Rel-19 work planning" },
  { code: "22.7", meetingId: "m", title: "Future Releases and time planning" },
  { code: "8", meetingId: "m", title: "Release 8 and earlier" },
];

describe("topicAgendaItems", () => {
  it("links by verbatim title", () => {
    expect(topicAgendaItems("Technical items for early consideration", items).map((a) => a.code)).toEqual(["7"]);
    expect(topicAgendaItems("21.7 Future Releases and time planning", items).map((a) => a.code)).toEqual(["22.7"]);
  });
  it("links written codes that exist", () => {
    expect(topicAgendaItems("Block approval of Agenda Items 8, 9", items).map((a) => a.code)).toEqual(["8"]);
  });
  it("does not guess", () => {
    expect(topicAgendaItems("LS In & LS Out proposals", items)).toEqual([]);
  });
});
