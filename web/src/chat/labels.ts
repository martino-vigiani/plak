import { mark, t } from "../i18n.ts";

/** Dai nomi degli strumenti di Claude a frasi per chi ascolta. */
const RULES: [RegExp, string][] = [
  [/import|youtube|download/, mark("Bringing in the audio")], [/separat/, mark("Separating the sounds")], [/transcri/, mark("Transcribing the notes")],
  [/convert/, mark("Changing the instrument")], [/accompan/, mark("Writing an accompaniment")], [/generat|neural/, mark("Generating the audio")],
  [/listen|ascolt|analy/, mark("Listening to the song")], [/compare/, mark("Comparing the versions")], [/export/, mark("Preparing the file")], // it
  [/instrument|catalog/, mark("Choosing the instrument")], [/pattern|note|midi|melod|drum/, mark("Writing the notes")],
  [/effect|mix|master|eq|volume/, mark("Adjusting the sound")], [/clip|split|cut|arrange|section/, mark("Arranging the parts")],
  [/tempo|transpos|key/, mark("Changing tempo and key")], [/undo|redo|history/, mark("Going back")],
  [/play|pause|seek|select|loop|open|ui/, mark("Moving the playhead there")], [/job|wait|status/, mark("Waiting for it to finish")],
  [/edit|ops|track|update|apply/, mark("Editing the project")], [/project|view|get|list|state|show/, mark("Looking at the project")],
];
/** Gli strumenti hanno nomi inglesi, `parola_parola`. Le conversazioni di prima hanno ancora quelli italiani. */
const OLD = new Map(("stato get_status,analizza analyze_song,leggi_progetto read_project,leggi_note read_notes,modifica edit_project,mixa mix_tracks,effetto set_effect,tempo_e_tonalita set_tempo_and_key,taglia edit_clips,annulla undo_changes,ascolta listen_back,suona control_playback,esporta export_song,aspetta wait_for_job,conferma ask_user,guida read_guide,strumenti find_instruments,importa import_song,separa separate_tracks,progetti manage_projects,salvati manage_saved,attrezzi custom_tools,remix remix_songs,parole read_lyrics,verifica check_transition,scrivi_parte write_part,scrivi_batteria write_drums,crea_beat create_beat,varianti manage_forks,accompagna add_accompaniment,converti convert_track,genera_neurale generate_audio").split(",").map((p) => p.split(" ") as [string, string])); // it
export const toolName = (name: string): string => OLD.get(name) ?? name;
export function stepLabel(name: string, _input?: unknown): string {
  const n = name.replace(/^mcp__[^_]+__/, "").toLowerCase();
  return t(RULES.find(([r]) => r.test(n))?.[1] ?? mark("Working on the project"));
}
