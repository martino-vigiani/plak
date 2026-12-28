"""Gli attrezzi: piccoli programmi su un progetto. Di serie in `serie/`, personali in PLAK_HOME/attrezzi.

Un attrezzo è un file Python solo:

    \"\"\"Una riga che dice cosa fa.\"\"\"
    PARAMETRI = {"traccia": ("voce", "la traccia da guardare"), "soglia": (0.5, "da 0 a 1")}   # nome: (valore iniziale, spiegazione)
    def esegui(o, traccia, soglia): ...   # `o` è il Banco; restituisce il testo da dire
    def prova(o): ...                     # si prova da solo: `o` è un Banco con un progetto finto; assert

Può usare numpy, scipy e la libreria standard. Non vede rete, file o altri programmi: tutto passa dal `Banco`."""
