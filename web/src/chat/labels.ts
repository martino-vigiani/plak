/** Dai nomi degli strumenti di Claude a frasi per chi ascolta. */
const RULES: [RegExp, string][] = [
  [/import|youtube|download/, "Porto dentro l'audio"], [/separat/, "Separo i suoni"], [/transcri/, "Trascrivo le note"],
  [/convert/, "Cambio strumento"], [/accompan/, "Scrivo un accompagnamento"], [/generat|neural/, "Genero l'audio"],
  [/listen|ascolt|analy/, "Ascolto il brano"], [/compare/, "Confronto le versioni"], [/export/, "Preparo il file"],
  [/instrument|catalog/, "Scelgo lo strumento"], [/pattern|note|midi|melod|drum/, "Scrivo le note"],
  [/effect|mix|master|eq|volume/, "Regolo il suono"], [/clip|split|cut|arrange|section/, "Sistemo le parti"],
  [/tempo|transpos|key/, "Cambio tempo e tonalità"], [/undo|redo|history/, "Torno indietro"],
  [/play|pause|seek|select|loop|open|ui/, "Porto il cursore nel punto giusto"], [/job|wait|status/, "Aspetto che finisca"],
  [/edit|ops|track|update|apply/, "Modifico il progetto"], [/project|view|get|list|state|show/, "Guardo il progetto"],
];
/** Gli strumenti hanno nomi inglesi, `parola_parola`. Le conversazioni di prima hanno ancora quelli italiani. */
const OLD = new Map(("stato get_status,analizza analyze_song,leggi_progetto read_project,leggi_note read_notes,modifica edit_project,mixa mix_tracks,effetto set_effect,tempo_e_tonalita set_tempo_and_key,taglia edit_clips,annulla undo_changes,ascolta listen_back,suona control_playback,esporta export_song,aspetta wait_for_job,conferma ask_user,guida read_guide,strumenti find_instruments,importa import_song,separa separate_tracks,progetti manage_projects,salvati manage_saved,attrezzi custom_tools,remix remix_songs,parole read_lyrics,verifica check_transition,scrivi_parte write_part,scrivi_batteria write_drums,crea_beat create_beat,varianti manage_forks,accompagna add_accompaniment,converti convert_track,genera_neurale generate_audio").split(",").map((p) => p.split(" ") as [string, string]));
export const toolName = (name: string): string => OLD.get(name) ?? name;
export function stepLabel(name: string, _input?: unknown): string {
  const n = name.replace(/^mcp__[^_]+__/, "").toLowerCase();
  return RULES.find(([r]) => r.test(n))?.[1] ?? "Lavoro sul progetto";
}
