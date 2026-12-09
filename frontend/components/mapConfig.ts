// Gemeinsame Konstanten, Typen und Hilfsfunktionen für die Karte und die Seitenleiste.
import type { BenchmarkSummary, Focus, ProtectedAlert, ValidationCase } from '../lib/hazardModel';

// Backend-Adresse
export const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

// Kartenrahmen
export const LAND: [[number, number], [number, number]] = [[-9.6, 36.9], [-6.1, 42.2]];

// Prognose-Stunden
export const HOURS = [3, 6, 12];
export const HOUR_LABELS = ['+3 h', '+6 h', '+12 h'];
export const STALE_MIN = 30;

const PORTUGAL = 'Europe/Lisbon';

export function clockTime(when: string | number | Date): string {
  const d = new Date(when);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString('en-GB', { timeZone: PORTUGAL, hour: '2-digit', minute: '2-digit' });
}

export function fullTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const text = d.toLocaleString('en-GB', {
    timeZone: PORTUGAL, day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  return `${text} (Portugal time)`;
}

function span(ms: number): string {
  const min = Math.max(0, Math.round(ms / 60_000));
  if (min < 60) return `${min} min`;
  const h = Math.round(min / 60);
  return h < 48 ? `${h} h` : `${Math.round(h / 24)} d`;
}

export function minutesText(min: number): string {
  return min < 120 ? `${Math.round(min)} min` : `about ${Math.round(min / 60)} h`;
}

export function timeAgo(iso: string, now = Date.now()): string {
  const ms = now - Date.parse(iso);
  return ms < 60_000 ? 'just now' : `${span(ms)} ago`;
}

const COMPASS = ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'];

export function windText(kmh: number, from: number): string {
  return `${Math.round(kmh)} km/h from the ${COMPASS[Math.round(from / 45) % 8]}`;
}

export type WindInfo = { kmh: number; from: number };
export type WindSource = WindInfo & { lon: number; lat: number };

export const REPLAY_HOURS = 168;

export function replayLabel(hoursAgo: number, now: number): string {
  if (hoursAgo <= 0) return 'Showing the situation now';
  const at = now - hoursAgo * 3_600_000;
  const day = new Date(at).toLocaleDateString('en-GB', { timeZone: PORTUGAL, day: 'numeric', month: 'short' });
  const h = Math.round(hoursAgo);
  const ago = h >= 24 ? `${Math.floor(h / 24)} d ${h % 24} h ago` : `${h} h ago`;
  return `Showing everything on ${day}, ${clockTime(at)} (${ago})`;
}

export type EventItem = { id: string; type: string; lon: number; lat: number; severity: number; ts: string;
  near: { name: string; km: number } | null; place: string; detail?: string; ended?: string };
export type EventGroup = { key: string; type: string; lon: number; lat: number; title: string; count: number;
  newest: string; severity: number; detail?: string; ended?: string };

// Anzeige-Texte
export function stormInfo(props: Record<string, unknown>, lat: number, lon: number):
  { title: string; kind: string; where: string; strength: string } {
  const kind = typeof props.kind === 'string' ? props.kind : 'Tropical storm';
  const where = typeof props.place === 'string' && props.place
    ? props.place
    : `${Math.abs(lat).toFixed(1)}°${lat >= 0 ? 'N' : 'S'}, ${Math.abs(lon).toFixed(1)}°${lon >= 0 ? 'E' : 'W'}`;
  const wind = Number(props.wind_kmh);
  const parts: string[] = [];
  if (wind > 0) parts.push(`${Math.round(wind)} km/h wind`);
  if (typeof props.alert === 'string' && props.alert) parts.push(`${props.alert.toLowerCase()} alert level`);
  return { title: `${kind}, ${where}`, kind, where, strength: parts.join(', ') || 'strength unknown' };
}

export function isOneOff(type: unknown): boolean {
  return type === 'fire' || type === 'earthquake';
}

export function hasStormInfo(type: unknown): boolean {
  return type === 'storm' || type === 'flood' || type === 'temperature';
}

export function placeName(props: Record<string, unknown>): string | undefined {
  return [props.place, props.name].find((x) => typeof x === 'string') as string | undefined;
}

function eventTitle(e: EventItem): string {
  if (e.type === 'fire') return e.near ? `Near ${e.near.name}` : 'Wildfire';
  return e.place || (EVENT_TYPES.find((t) => t.id === e.type)?.short ?? 'Storm');
}

// Nahe Brände bündeln
export function groupEvents(items: EventItem[]): EventGroup[] {
  const groups: EventGroup[] = [];
  for (const e of [...items].sort((a, b) => b.severity - a.severity)) {
    const same = e.type === 'fire'
      ? groups.find((g) => g.type === 'fire' && Math.abs(g.lon - e.lon) < 0.03 && Math.abs(g.lat - e.lat) < 0.03)
      : undefined;
    if (same) {
      same.count += 1;
      if (Date.parse(e.ts) > Date.parse(same.newest)) same.newest = e.ts;
    } else {
      groups.push({ key: e.id, type: e.type, lon: e.lon, lat: e.lat, title: eventTitle(e), count: 1,
        newest: e.ts, severity: e.severity, detail: e.detail, ended: e.ended });
    }
  }
  return groups.sort((a, b) => Date.parse(b.newest) - Date.parse(a.newest));
}

// Assistent
export const AI_STORAGE_KEY = 'crismap-ai';
export type AiEvent = { id: string; type: string; label: string; lng: number; lat: number; test?: boolean };
export const EVENT_TOPIC: Record<string, string> = {
  fire: 'fires', earthquake: 'quakes', storm: 'storms', flood: 'floods', temperature: 'temperature' };

export function aiEnabled(): boolean {
  try {
    return window.localStorage.getItem(AI_STORAGE_KEY) !== 'off';
  } catch {
    return true;
  }
}

export const MAX_TEST_FIRES = 5;
export type TestFire = { id: string; lon: number; lat: number; at: string };

export type RouteInfo = { state: string; minutes?: number; slack_min?: number | null; fire_km?: number | null };

export type ProtectedInfo = { available: boolean; alerts: ProtectedAlert[] };

export function uniqueAlerts(alerts: ProtectedAlert[]): ProtectedAlert[] {
  const best = new Map<string, ProtectedAlert>();
  for (const a of alerts) {
    const cur = best.get(a.area_code);
    if (!cur || a.hours < cur.hours) best.set(a.area_code, a);
  }
  return [...best.values()].sort((a, b) => a.hours - b.hours || a.area_name.localeCompare(b.area_name));
}

export type Place = { name: string; lon: number; lat: number; status_now: string; level: string;
  latest_departure_h: number | null; leave_by: string | null };

// Schalter
export type Toggles = {
  fire: boolean; quake: boolean; storm: boolean; flood: boolean; temperature: boolean; minor: boolean;
  group: boolean; replay: boolean;
  forecast: boolean; wind: boolean; escape: boolean; warn: boolean; protectedAreas: boolean;
  sim: boolean; validation: boolean;
};
export const DEFAULT_ON: Toggles = {
  fire: true, quake: true, storm: true, flood: true, temperature: true, minor: false, group: true, replay: false,
  forecast: false, wind: false, escape: false, warn: false, protectedAreas: false,
  sim: false, validation: false,
};

export type WarningsResult = { state: string; places: Place[] };
type SimView = { zones: { features: object[] }; warnings: WarningsResult };
export type SimResult = { state: string; params: { speed_factor: number; turn_deg: number };
  before: SimView; after: SimView };

export const SIM_SPEED = { min: 0.5, max: 3, step: 0.1, start: 1 };
export const SIM_TURN = { min: -180, max: 180, step: 5, start: 0 };

export function speedText(factor: number): string {
  return factor === 1 ? 'unchanged' : `${factor.toFixed(1)}x ${factor > 1 ? 'stronger' : 'weaker'}`;
}

export function turnText(deg: number): string {
  if (deg === 0) return 'unchanged';
  return `${Math.abs(deg)}° ${deg > 0 ? 'clockwise' : 'counter-clockwise'}`;
}

export type EventLayerType = { id: string; key: 'fire' | 'quake' | 'storm' | 'flood' | 'temperature'; color: string;
  label: string; short: string };

// Ereignis-Arten
export const EVENT_TYPES: EventLayerType[] = [
  { id: 'fire', key: 'fire', color: '#e8590c', label: 'Wildfires', short: 'Wildfire' },
  { id: 'earthquake', key: 'quake', color: '#8d5524', label: 'Earthquakes', short: 'Earthquake' },
  { id: 'storm', key: 'storm', color: '#7048e8', label: 'Storms', short: 'Storm' },
  { id: 'flood', key: 'flood', color: '#0ca5b0', label: 'Floods', short: 'Flood' },
  { id: 'temperature', key: 'temperature', color: '#f59f00', label: 'Temperature warnings', short: 'Temperature' },
];

// Prüfung alter Brände
export const VALIDATION_REAL = '#343a40';
export const VALIDATION_MODEL = '#c92a2a';

export function accuracyFocus(cases: ValidationCase[] | null): Focus[] {
  return (cases ?? []).map((c) => ({ lat: c.lat, lon: c.lon }));
}

// Fester Text
export function accuracyText(cases: ValidationCase[] | null, summary?: BenchmarkSummary | null): string {
  if (!cases || cases.length === 0) return 'The comparison with past fires is not available right now.';
  const lines = cases.map((c) => `${c.name}: our ${c.hours} h zone covered ${c.covered_pct}% of the area that really burned, `
    + `and ${c.unburnt_pct}% of the zone did not burn.`);
  const avg = summary ? ` Over ${summary.n} other past fires (not used for tuning) the zone covered a median of ${Math.round(summary.covered_pct)}% `
    + `of the real burned area and ${Math.round(summary.unburnt_pct)}% of the zone did not burn.` : '';
  return `Accuracy check (estimate): we replayed ${cases.length} past fires, small and large, with the real wind of that day and compared `
    + `our zone with the area that really burned. ${lines.join(' ')} The real area is the final burn of each fire, `
    + `our zone covers as many hours as the fire lasted, so the model is a rough guide.${avg} `
    + 'The map now shows the real area (dark) with our likely zone and possible zone (red).';
}

export const PROTECTED_COLOR = '#1b7a3a';

// Zonen-Füllungen
export const ZONE_FILLS = [['zones-possible', '#fa5252', 0.16], ['zones-core', '#e03131', 0.24],
  ['zones-core1', '#e03131', 0.12], ['zones-core2', '#c92a2a', 0.14]] as const;

// Echte Kartenfarbe
function blend(layers: readonly (readonly [string, number])[]): string {
  const rgb = [255, 255, 255];
  for (const [hex, a] of layers) {
    const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
    for (let i = 0; i < 3; i++) rgb[i] = rgb[i] * (1 - a) + c[i] * a;
  }
  return `rgb(${rgb.map(Math.round).join(',')})`;
}

// Legende wie Karte
const [POSSIBLE, CORE, CORE1, CORE2] = ZONE_FILLS.map(([, hex, a]) => [hex, a] as const);
export const ZONE_LEGEND = {
  possible: blend([POSSIBLE]),
  sim: blend([['#fa5252', 0.2], ['#e03131', 0.34]]),
  likely: `linear-gradient(135deg, ${blend([POSSIBLE, CORE])}, ${blend([POSSIBLE, CORE, CORE1, CORE2])})`,
};
export const ROUTE_COLOR = '#2b8a3e';

export const PLACE_COLOR: Record<string, string> = {
  red: '#c92a2a', orange: '#f76707', green: '#2b8a3e', unknown: '#868e96' };
export const PLACE_LABEL: Record<string, string> = {
  red: 'Cut off or leave now', orange: 'Leave soon', green: 'Escape open', unknown: 'Unknown' };

// Abfahrts-Text
export function leaveText(p: Place): string {
  if (p.level === 'green') return 'Escape route open (estimate)';
  if (p.level === 'unknown') return 'No road data for this place';
  if (p.status_now === 'dead_end') return 'May already be cut off (estimate)';
  if (p.latest_departure_h == null || String(p.latest_departure_h) === 'null') return 'No safe departure time found (estimate)';
  if (Number(p.latest_departure_h) === 0 || !p.leave_by) return 'Leave now (estimate)';
  return `Leave by ${clockTime(p.leave_by)} at the latest (estimate)`;
}

export const fc = (features: object[]) => ({ type: 'FeatureCollection', features }) as never;

export function describeEscape(r: RouteInfo) {
  switch (r.state) {
    case 'loading': return 'Calculating route...';
    case 'safe': return 'This spot is outside the forecast fire zones.';
    case 'dead_end': return 'No safe route: the fire may cut off every road before you get out (estimate).';
    case 'no_roads': return 'No road found near this point.';
    case 'outside': return 'Please click inside Portugal.';
    case 'no_fire': return 'No active fire, so there is nothing to flee from.';
    default: return 'Route currently unavailable.';
  }
}
