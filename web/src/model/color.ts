/** Colori delle tracce: il tono pieno per l'onda, uno leggibile (AA) per i testi, secondo il tema. */
type RGB = [number, number, number];

export const palette = ["#EC4899", "#06B6D4", "#84CC16", "#F97316", "#8B5CF6", "#10B981", "#3B5BFF", "#F59E0B"];

const byRole: Record<string, string> = {
  vocals: "#FF5A5F", drums: "#0A0A0A", kick: "#0A0A0A", snare: "#0A0A0A", toms: "#0A0A0A", hihat: "#0A0A0A", cymbals: "#0A0A0A",
  bass: "#3B5BFF", guitar: "#F59E0B", piano: "#10B981", other: "#8B5CF6",
};
export const roleColor = (role: string, used: string[] = []): string =>
  byRole[role] ?? palette.find((c) => !used.some((u) => u.toUpperCase() === c)) ?? palette[used.length % palette.length] ?? "#EC4899";

const parse = (hex: string): RGB => {
  const h = hex.replace("#", "");
  const n = Number.parseInt(h.length === 3 ? h.replace(/./g, "$&$&") : h.slice(0, 6), 16) || 0;
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
};
const lum = ([r, g, b]: RGB): number => {
  const f = (v: number) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
};
const contrast = (a: RGB, b: RGB): number => {
  const x = lum(a), y = lum(b);
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
};
const mix = (a: RGB, b: RGB, k: number): RGB => [0, 1, 2].map((i) => Math.round((a[i] as number) + ((b[i] as number) - (a[i] as number)) * k)) as RGB;
const css = (c: RGB): string => `rgb(${c.join(" ")})`;

export interface Tone { wave: RGB; css: string; ink: string }
const cache = new Map<string, Tone>();

export function tone(color: string, dark: boolean): Tone {
  const key = `${color}${dark}`;
  const hit = cache.get(key);
  if (hit) return hit;
  let c = parse(color);
  const bg: RGB = dark ? [11, 11, 11] : [255, 255, 255];
  const pole: RGB = dark ? [255, 255, 255] : [0, 0, 0];
  // I toni senza colore (batteria) sono l'inchiostro del tema.
  if (Math.max(...c) - Math.min(...c) < 16 && (lum(c) < 0.05 || lum(c) > 0.85)) c = dark ? [242, 242, 242] : [10, 10, 10];
  let wave = c;
  for (let k = 0; contrast(wave, bg) < (dark ? 3.6 : 2) && k < 1; k += 0.05) wave = mix(c, pole, k);
  let ink = c;
  for (let k = 0; contrast(ink, bg) < 5.1 && k < 1; k += 0.04) ink = mix(c, pole, k);
  const t = { wave, css: css(wave), ink: css(ink) };
  cache.set(key, t);
  return t;
}
