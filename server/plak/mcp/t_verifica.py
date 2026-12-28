"""Il controllo di un passaggio: si capisce la frase, si pestano le voci, tornano i colpi."""
from __future__ import annotations

from typing import Any

import anyio.to_thread

from . import fmt
from .app import tool
from .stdio import Context
from .studio import check, pending, studio
from .t_parole import stamp


@tool("check_transition", read=True)
async def verifica(ctx: Context, progetto: str = "", punto: str = "", secondi: float = 8, rileggi: bool = True) -> str:
    """Controlla un passaggio o un taglio di voce sul risultato finito: parole tagliate, voci accavallate, buchi, colpi doppi o fuori tempo, e rilegge il testo cantato per capire se la frase ha senso. Dopo ogni `remix_songs`.

    punto: vuoto = dove si incontrano i due brani, o il cursore. secondi: quanto guardare prima e dopo. rileggi=false: più veloce, senza il testo."""
    def start() -> dict[str, Any]:
        studio.demone.ensure()
        project = studio.project(progetto)
        playhead = studio.ui().get("playhead")
        params: dict[str, Any] = {"around": max(2.0, min(secondi, 20.0)), "read": rileggi}
        if punto:
            params["at"] = studio.grid(project).time(punto, playhead)
        elif playhead is not None:
            params["cursor"] = playhead
        return studio.start_job("seam", params, project["id"])

    job = await anyio.to_thread.run_sync(start)
    job = await studio.follow(ctx, job["id"])
    check(job)
    return await anyio.to_thread.run_sync(show, job) if job["status"] == "done" else pending(job)


def show(job: dict[str, Any]) -> str:
    result, project = job["result"], studio.project(job["projectId"])
    grid = studio.grid(project)

    def when(start: float, end: float = 0) -> str:
        return f"{stamp(start)}{f'-{stamp(end)}' if end - start > 0.05 else ''} (b{grid.label(start)})"

    lines = [f"{fmt.quote(project['name'], 60)}, {when(result['at'])}. {result['verdict']}."]
    minor = [f for f in result["faults"] if f["severity"] == "lieve"]
    for f in [f for f in result["faults"] if f not in minor[2:]][:12]:
        lines.append(f"- [{f['severity']}] {when(f['start'], f['end'])}: {fmt.clean(f['text'], 260, quotes=True)}. Rimedio: {f['remedy']}.")
    if len(minor) > 2:
        lines.append(f"- altri {len(minor) - 2} lievi: {', '.join(when(f['start']) for f in minor[2:8])}")
    lines += [f"Nota: {fmt.clean(n, 240, quotes=True)}." for n in list(dict.fromkeys(result["notes"]))[:6]]
    if reading := result.get("reading"):
        lines += [f"Testo atteso: {fmt.clean(reading['expected'], 700, quotes=True)}", f"Testo sentito ({round(reading['like'] * 100)}% uguale): {fmt.clean(reading['heard'] or 'niente', 700, quotes=True)}",
                  "Leggi il testo sentito: se la frase non ha senso, cambia le parole su cui passare."]
    return "\n".join(lines)
