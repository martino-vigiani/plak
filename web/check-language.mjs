// The same check as scripts/check-language.py, for the interface.  node web/check-language.mjs [part of a path…]
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { parseSync } from "vite";

const root = dirname(fileURLToPath(import.meta.url)), only = process.argv.slice(2);
const italian = /[àèéìòù]|\b(il|gli|una|uno|dei|del|della|dello|delle|degli|dal|dalla|che|non|con|sono|alla|allo|alle|nel|nella|sul|sulla|di|da|traccia|tracce|brano|brani|progetto|progetti|battuta|battute|voce|voci|nota|qui|questo|questa|senza|tutto|tutte|serve|manca|deve|dopo|dove|quando|quanto|ogni|anche|oppure|fatto|nessun|nessuna|nessuno|troppo|meno|suono|suoni|strumento|strumenti|ritornello|strofa|batteria|basso|accordi|inizio|modifica|modifiche|valore|errore|lavoro|vuoto|scegli|aggiungi|togli|elimina|annulla|ripristina|chiudi|apri|cerca|altro|cambia|riprova|ascolta|muto|copia|incolla|invia|ferma|taglia|punto|punti|esporta|importa|crea|nuovo|nuova|sposta|chiedi|variante|varianti|attrezzi)\b/i;
const walk = (d) => readdirSync(d).flatMap((f) => { const p = join(d, f); return statSync(p).isDirectory() ? walk(p) : /\.tsx?$/.test(f) ? [p] : []; });
const problems = [], used = new Set(), catalog = new Map(), holes = (s) => [...new Set(s.match(/\{\w+\}/g) ?? [])].sort().join();
for (const f of readdirSync(join(root, "src/locales/it"))) for (const [k, v] of Object.entries(JSON.parse(readFileSync(join(root, "src/locales/it", f), "utf8")))) {
  const at = `src/locales/it/${f}:1`;
  if (catalog.has(k) && catalog.get(k)[0] !== v) problems.push([at, `“${k}” has another translation in ${catalog.get(k)[1]}: tell them apart with ##`]);
  catalog.set(k, [v, f]);
  if (holes(k) !== holes(v)) problems.push([at, `placeholders differ: “${k}” / “${v}”`]);
}
for (const file of [...walk(join(root, "src")), ...walk(join(root, "mock"))]) {
  const text = readFileSync(file, "utf8"), lines = text.split("\n");
  const { program, errors } = parseSync(file, text);
  if (errors.length) { problems.push([`${relative(root, file)}:1`, errors[0].message]); continue; }
  const line = (n) => text.slice(0, n.start).split("\n").length;
  const say = (n, what) => problems.push([`${relative(root, file)}:${line(n)}`, what]);
  const plain = (n) => n?.type === "Literal" && typeof n.value === "string" ? n.value : n?.type === "TemplateLiteral" && !n.expressions.length ? n.quasis[0].value.cooked : null;
  const key = (n) => {
    if (n?.type === "ConditionalExpression") { key(n.consequent); key(n.alternate); return; }
    const k = plain(n);
    if (k !== null) { used.add(k); if (!catalog.has(k)) say(n, `no Italian version of “${k}”`); }
    else if (n?.type === "TemplateLiteral" || n?.type === "BinaryExpression") say(n, "t(…) wants a plain text with {placeholders}, not a built one");
  };
  const visit = (n) => {
    if (!n || typeof n !== "object") return;
    if (Array.isArray(n)) { n.forEach(visit); return; }
    if (n.type === "ImportDeclaration") return;
    if (n.type === "CallExpression" && ["t", "mark", "plural"].includes(n.callee.name)) (n.callee.name === "plural" ? n.arguments.slice(1, 3) : n.arguments.slice(0, 1)).forEach(key);
    const said = n.type === "Literal" && typeof n.value === "string" ? n.value : n.type === "JSXText" ? n.value : n.type === "TemplateElement" ? n.value.cooked ?? "" : "";
    if (said && !lines[line(n) - 1].trimEnd().endsWith("// it")) {
      if (italian.test(said)) say(n, `Italian: ${said.trim().replace(/\s+/g, " ").slice(0, 110)}`);
      else if (n.type === "JSXText" && !["Plak", "Claude"].includes(said.trim()) && /\p{L}{2}/u.test(said)) say(n, `not in t(…): ${said.trim().slice(0, 80)}`);
    }
    for (const k in n) if (k !== "type" && k !== "start" && k !== "end") visit(n[k]);
  };
  visit(program);
}
for (const [k, [, f]] of catalog) if (!used.has(k)) problems.push([`src/locales/it/${f}:1`, `nobody uses “${k}”`]);
const shown = problems.filter(([at]) => !only.length || only.some((o) => at.includes(o)));
for (const [at, what] of shown) console.log(`web/${at}: ${what}`);
console.log(shown.length ? `${shown.length} to fix` : "ok");
process.exit(shown.length ? 1 : 0);
