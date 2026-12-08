import { strFromU8, unzipSync } from "fflate";

type References = { before: number[]; during: number[] };

// The guide table has explicit phase columns. Never read guidance/MCC Tdocs.
export function ctReadmeReferences(bytes: Uint8Array): References {
  const files = unzipSync(bytes, { filter: (file) => /^ppt\/slides\/slide\d+\.xml$/.test(file.name) });
  const refs: References = { before: [], during: [] };
  for (const xml of Object.values(files).map((file) => strFromU8(file))) {
    for (const table of xml.matchAll(/<a:tbl\b[^>]*>([\s\S]*?)<\/a:tbl>/g)) {
      let before = -1;
      let during = -1;
      for (const row of (table[1] ?? "").matchAll(/<a:tr\b[^>]*>([\s\S]*?)<\/a:tr>/g)) {
        const cells = [...(row[1] ?? "").matchAll(/<a:tc\b[^>]*>([\s\S]*?)<\/a:tc>/g)].map(
          (cell) => [...(cell[1] ?? "").matchAll(/<a:t\b[^>]*>([\s\S]*?)<\/a:t>/g)]
            .map((part) => (part[1] ?? "").replace(/&apos;/g, "'").replace(/&#8217;/g, "’").replace(/&amp;/g, "&")).join(" "),
        );
        cells.forEach((value, index) => {
          if (/\bbefore\s+meeting\b/i.test(value)) before = index;
          if (/\bduring\s+meeting\b/i.test(value)) during = index;
        });
        const label = cells[0] ?? "";
        const schedule = /meeting\s+schedule\s*\/\s*agenda/i.test(label);
        const notes = /draft\s+minutes\s*\/\s*notes/i.test(label);
        if (!schedule && !notes) continue;
        for (const [phase, index] of [["before", before], ["during", during]] as const) {
          let body = cells[index] ?? "";
          if (notes) {
            const chair = /CT\s+Chair[’']?s\s+notes\s*:/i.exec(body);
            if (!chair) continue;
            body = body.slice(chair.index + chair[0].length);
          }
          for (const match of body.matchAll(/\b(?:CT|CP)[-\s]+(\d{6,7})\b/gi)) {
            refs[phase].push(Number(match[1]));
          }
        }
      }
    }
  }
  return { before: [...new Set(refs.before)], during: [...new Set(refs.during)] };
}

export function ctTdocAccept(name: string, referenced: number[] | null): boolean {
  const match = /^(?:CP|CT)-(\d{6,7})\.zip$/i.exec(name);
  if (!match?.[1]) return false;
  const number = Number(match[1]);
  return referenced === null ? Math.floor((number % 10000) / 100) === 30 : referenced.includes(number);
}