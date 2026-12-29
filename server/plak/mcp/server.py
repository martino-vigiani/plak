"""Server MCP di Plak su stdio: `python -m plak.mcp.server` (PLAK_PORT per la porta del demone)."""
from __future__ import annotations

from . import t_attrezzi, t_canzoni, t_conferma, t_crea, t_helpers, t_leggi, t_modifica, t_parole, t_progetti, t_prova, t_remix, t_salvati, t_screen, t_scrivi, t_uscita, t_unisci, t_varianti, t_verifica  # noqa: F401  (registrano gli strumenti)
from .app import mcp


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
