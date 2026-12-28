"""Programmini Python usa e getta: si provano su una copia, e se vanno bene si applicano."""
from __future__ import annotations

from typing import Any

import anyio.to_thread

from .app import tool
from .stdio import Context
from .studio import pending, studio
from .t_attrezzi import esito


@tool("run_code", destructive=True)
async def codice(ctx: Context, codice: str, applica: bool = False, progetto: str = "") -> str:
    """Esegue subito un programmino Python scritto da te, senza salvarlo: contare, misurare, cercare nell'audio, creare suoni nuovi che si adattano al brano (`suoni`: archi, organo, synth, pad, tastiere, batteria, salite e botti; come si usa in read_guide("suoni")), rimontare clip con un calcolo. È la via più diretta quando nessuno strumento fa esattamente ciò che serve.

    Gira su una COPIA del progetto e risponde col valore dell'ultima riga; con applica=true lavora sul progetto vero (un errore a metà lo rimette com'era).
    Già pronti: `np`, `SR`, `suoni` e `o`: o.progetto, o.tracce("vocals"), o.traccia("voce"), o.audio(traccia, da, a), o.livello(traccia, da, a), o.parole(), o.frase("taglia un dito") → {start, end} al centesimo, o.ascolta(da, a) → le parole che si capiscono adesso, o.intona(audio, semitoni, durata), o.secondi("battuta 9"), o.movimenti(), o.altro("Pablo"), o.applica([operazioni di edit_project], "etichetta"), o.curva(traccia, [(secondi, dB)…]) → operazione di volume, o.nuova_traccia(nome, audio, inizio).
    Solo numpy e scipy, 120 secondi. Restituisci poco: ciò che risponde resta nella conversazione. La guida completa è `custom_tools` «leggi» senza nome."""
    def parti() -> dict[str, Any]:
        studio.demone.ensure()
        pid = studio.project_id(progetto)
        studio.worked(pid)
        return studio.start_job("attrezzo.codice", {"codice": codice, "applica": applica}, pid)

    job = await studio.follow(ctx, (await anyio.to_thread.run_sync(parti))["id"])
    return esito(job) if job["status"] in ("done", "error", "cancelled") else pending(job)
