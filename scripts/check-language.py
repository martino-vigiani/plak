"""Every text the user reads has its Italian version, and no Italian is left where the source must be English.

    python3 scripts/check-language.py [part of a path…]      # server and guides, only the files given if any
    node web/check-language.mjs [part of a path…]            # interface

Words that are recognised in Italian on purpose: end the line with `# it` (Python) or `// it` (TypeScript)."""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "server/plak"
ITALIAN = re.compile(r"[àèéìòù]|\b(il|lo|gli|una|uno|dei|del|della|dello|delle|degli|dal|dalla|che|chi|non|per|con|sono|è|si|ci|al|alla|allo|alle|ai|nel|nella|nelle|sul|sulla|su|di|da|"
                     r"traccia|tracce|brano|brani|progetto|progetti|battuta|battute|voce|voci|nota|qui|già|questo|questa|senza|solo|tutto|tutti|tutte|serve|manca|mancano|deve|devono|può|"
                     r"prima|dopo|dove|come|quando|quanto|ogni|anche|oppure|ora|fatto|fatta|nessun|nessuna|nessuno|troppo|meno|suono|suoni|strumento|strumenti|ritornello|strofa|secondi|"
                     r"batteria|basso|accordi|chitarra|pianoforte|archi|cassa|rullante|piatti|inizio|modifica|modifiche|valore|errore|lavoro|vuoto|scegli|usa|aggiungi|togli|elimina)\b", re.I)
FINE = re.compile(r"\b(a cappella|solo|per|come|ora|usa|da capo|al|ai|si|lo|ci|chi|con|coda|tutti|su|di|prima)\b", re.I)    # also English, or musical terms
HOLES = re.compile(r"\{(\w+)[^}]*\}")


def italian(text: str) -> bool:
    return bool(ITALIAN.search(FINE.sub(" ", text)))


def docstrings(tree: ast.Module) -> dict[int, bool]:
    """Docstrings, and whether Claude reads them (`@tool(…)`)."""
    out = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
            decorated = any(re.match(r"tool\(", ast.unparse(d)) for d in getattr(n, "decorator_list", []))
            out[id(n.body[0].value)] = decorated
    return out


def labels(tree: ast.Module) -> list[tuple[str, int]]:
    """What a built-in tool shows in its form: the explanations of its parameters and the choices written in words."""
    out = []
    for n in tree.body:
        if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "PARAMETERS" and isinstance(n.value, ast.Dict):
            for v in n.value.values:
                out.append((v.elts[1].value, v.lineno))
                out += [(c.value + "##choice", v.lineno) for c in getattr(v.elts[2], "elts", []) if isinstance(c, ast.Constant) and isinstance(c.value, str) and c.value.isalpha()] if len(v.elts) > 2 else []
    return out


def main(only: list[str]) -> int:
    problems, used = [], set()
    catalog: dict[str, tuple[str, str]] = {}
    for path in sorted((CODE / "locales/it").glob("*.json")):
        for key, value in json.loads(path.read_text()).items():
            if key in catalog and catalog[key][0] != value:
                problems.append((path, 1, f"“{key}” has another translation in {catalog[key][1]}: tell them apart with ##"))
            catalog[key] = (value, path.name)
            if sorted(set(HOLES.findall(key))) != sorted(set(HOLES.findall(value))):
                problems.append((path, 1, f"placeholders differ: “{key}” / “{value}”"))
            if italian(key):
                problems.append((path, 1, f"this key looks Italian: “{key}”"))
    for path in sorted(CODE.rglob("*.py")):
        source = path.read_text()
        tree, lines = ast.parse(source), source.splitlines()
        docs, builtin = docstrings(tree), path.parent.name == "serie"
        if builtin and (d := ast.get_docstring(tree)):
            used.add(first := d.strip().split("\n\n")[0].replace("\n", " "))
            if first not in catalog:
                problems.append((path, 1, f"no Italian version of “{first}”"))
        for text, line in labels(tree) if builtin else ():
            used.add(text)
            if text not in catalog:
                problems.append((path, line, f"no Italian version of “{text}”"))
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and (name := n.func.id if isinstance(n.func, ast.Name) else n.func.attr if isinstance(n.func, ast.Attribute) else "") in ("t", "mark", "plural", *(("say",) if builtin else ())):
                for arg in n.args[1:3] if name == "plural" else n.args[:1]:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        used.add(arg.value)
                        if arg.value not in catalog:
                            problems.append((path, arg.lineno, f"no Italian version of “{arg.value}”"))
                    elif isinstance(arg, (ast.JoinedStr, ast.BinOp)):
                        problems.append((path, arg.lineno, "t(…) wants a plain text with {placeholders}, not a built one"))
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and docs.get(id(n), True) and italian(n.value):
                if not any(line.rstrip().endswith("# it") for line in lines[n.lineno - 1:n.end_lineno]):
                    problems.append((path, n.lineno, f"Italian: {' '.join(n.value.split())[:110]}"))
    for key, (_, name) in catalog.items():
        if key not in used:
            problems.append((CODE / "locales/it" / name, 1, f"nobody uses “{key}”"))
    for path in [*CODE.rglob("*.md"), *(ROOT / "docs").glob("*.md"), ROOT / "AGENTS.md", ROOT / "DESIGN.md", ROOT / "engine/README.md"]:
        for i, line in enumerate(path.read_text().splitlines(), 1):
            if italian(line) and "<!-- it -->" not in line:
                problems.append((path, i, f"Italian: {line.strip()[:110]}"))
    shown = [p for p in problems if not only or any(o in str(p[0]) for o in only)]
    for path, line, text in shown:
        print(f"{path.relative_to(ROOT)}:{line}: {text}")
    print(f"{len(shown)} to fix" if shown else "ok")
    return bool(shown)


sys.exit(main(sys.argv[1:]))
