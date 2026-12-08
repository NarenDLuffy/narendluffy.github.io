import type { AgendaItem } from "@/types/schedule";

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

/**
 * Agenda items a chair's topic line refers to, never guessed: agenda numbers
 * written in the line that exist, or the agenda item whose title equals or
 * contains the line's words verbatim (unique match only).
 */
export function topicAgendaItems(topic: string, items: AgendaItem[]): AgendaItem[] {
  const byCode = new Map(items.map((a) => [a.code, a]));
  const written = [...topic.matchAll(/(?<![\d.])\d+(?:\.\d+)*(?![\d.])/g)]
    .map((m) => byCode.get(m[0]))
    .filter((a): a is AgendaItem => !!a);
  const text = norm(topic.replace(/^\s*\d+(?:\.\d+)*\s+/, ""));
  const titled =
    text.length >= 8
      ? items.filter((a) => {
          const t = norm(a.title);
          return t === text || (` ${t} `).includes(` ${text} `);
        })
      : [];
  const out = [...written, ...(titled.length === 1 ? titled : [])];
  return [...new Map(out.map((a) => [a.code, a])).values()];
}
