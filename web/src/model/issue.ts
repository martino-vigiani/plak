import type { Idea, Tool } from "../state/api.ts";

const NEW = "https://github.com/martino-vigiani/plak/issues/new", LONGEST = 6000;     // GitHub answers with an error somewhere between 6500 and 7000

/** Names of people would be notified and tags would disappear: on GitHub they must stay plain text. */
const plain = (s: string): string => s.replace(/\s+/g, " ").trim().replaceAll("<", "&lt;").replaceAll("@", "@<!-- -->");
const address = (title: string, body: string): string => `${NEW}?${new URLSearchParams({ title, body })}`;
/** A fence longer than any the code contains. */
const fenced = (code: string): string => { const f = "`".repeat(Math.max(3, ...[...code.matchAll(/`+/g)].map((m) => m[0].length + 1))); return `${f}python\n${code.trim()}\n${f}`; };

/** The page of a new issue, already written: whoever is reading checks it and sends it from there. English headings, for whoever receives it.
 *  `paste`: the code, when it is too long for an address and has to be pasted. */
export function issue(title: string, parts: [string, string][], tool = "", code = ""): { url: string; paste: string } {
  const write = (cut: number, last: string) => [...parts.filter(([, x]) => x).map(([h, x]) => `### ${h}\n\n${plain(x.length > cut ? `${x.slice(0, cut)}…` : x)}`), ...(last ? [last] : []), "<sub>Written by Claude in Plak, sent by the person using it.</sub>"].join("\n\n");
  const name = `### Tool: \`${tool}\``, whole = address(title, write(1000, code && `${name}\n\n${fenced(code)}`));
  if (whole.length <= LONGEST) return { url: whole, paste: "" };
  const last = code && `${name}\n\n(paste the code here: it is already copied)`;
  let cut = 1000, url = address(title, write(cut, last));
  while (url.length > LONGEST && cut > 200) url = address(title, write(cut -= 100, last));
  return { url, paste: code && fenced(code) };
}
export const ideaIssue = (i: Idea, code: string): { url: string; paste: string } =>
  issue(i.titolo, [["What it was doing", i.cosa], ["What was missing", i.mancava], ["How it should work", i.come], ["Example", i.esempio]], i.attrezzo, code); // it
export const toolIssue = (x: Tool, code: string): { url: string; paste: string } => issue(`Add \`${x.nome}\` to Plak`, [["What it does", x.descrizione]], x.nome, code);
