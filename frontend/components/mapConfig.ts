// Gemeinsame Konstanten, Typen und Hilfsfunktionen für die Karte und die Seitenleiste.
import type { ProtectedAlert } from '../lib/hazardModel';

export const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

// Gebiet (west, süd, ost, nord), gleich wie BBOX_SEA im Backend
export const AREA = [-13.0, 35.0, -5.5, 43.0];
// Festland, bestimmt den kleinsten erlaubten Zoom
export const LAND: [[number, number], [number, number]] = [[-9.6, 36.9], [-6.1, 42.2]];

export const HOURS = [3, 6, 12];
export const HOUR_LABELS = ['+3 h', '+6 h', '+12 h'];

export type ProtectedInfo = { available: boolean; alerts: ProtectedAlert[] };

// Pro Schutzgebiet nur der früheste Alarm, früheste zuerst
export function uniqueAlerts(alerts: ProtectedAlert[]): ProtectedAlert[] {
  const best = new Map<string, ProtectedAlert>();
  for (const a of alerts) {
    const cur = best.get(a.area_code);
    if (!cur || a.hours < cur.hours) best.set(a.area_code, a);
  }
  return [...best.values()].sort((a, b) => a.hours - b.hours || a.area_name.localeCompare(b.area_name));
}

export function alertText(a: ProtectedAlert): string {
  return `Fire may reach ${a.area_name} (${a.area_code}) ${a.hours === 0 ? 'now' : `within ${a.hours} h`} (estimate)`;
}

export type Place = { name: string; lon: number; lat: number; status_now: string;
  latest_departure_h: number | null };

export type Toggles = {
  fire: boolean; quake: boolean; storm: boolean; group: boolean;
  forecast: boolean; escape: boolean; warn: boolean; protectedAreas: boolean;
};
// Live-Ereignisse und Gruppieren sind an, alle Zusatz-Ebenen aus (die Warnung läuft immer automatisch)
export const DEFAULT_ON: Toggles = {
  fire: true, quake: true, storm: true, group: true,
  forecast: false, escape: false, warn: false, protectedAreas: false,
};

export const EVENT_TYPES: { id: string; key: 'fire' | 'quake' | 'storm'; color: string;
  label: string; short: string }[] = [
  { id: 'fire', key: 'fire', color: '#e8590c', label: 'Wildfire hotspots (satellite)', short: 'Wildfire hotspot' },
  { id: 'earthquake', key: 'quake', color: '#1c7ed6', label: 'Earthquakes', short: 'Earthquake' },
  { id: 'storm', key: 'storm', color: '#7048e8', label: 'Storm alerts (GDACS)', short: 'Storm alert' },
];

export const PROTECTED_COLOR = '#2b8a3e';

export const PLACE_COLOR: Record<string, string> = {
  dead_end: '#c92a2a', tight: '#f76707', ok: '#2b8a3e', unknown: '#868e96' };
export const PLACE_LABEL: Record<string, string> = {
  dead_end: 'May be cut off', tight: 'Escape is tight', ok: 'Escape open', unknown: 'Unknown' };

export const fc = (features: object[]) => ({ type: 'FeatureCollection', features }) as never;

export function describeEscape(r: { state: string; minutes?: number; slack_min?: number | null;
  ready?: number; total?: number }) {
  switch (r.state) {
    case 'ok':
      return `Safe route found: about ${r.minutes} min by car. ` + (r.slack_min == null
        ? 'The fire does not reach the route within 12 h.'
        : `Tightest margin before the fire: ${r.slack_min} min.`) + ' Estimate.';
    case 'safe': return 'This spot is outside the forecast fire zones.';
    case 'dead_end': return 'No safe route: the fire may cut off every road before you get out (estimate).';
    case 'no_roads': return 'No road found near this point.';
    case 'outside': return 'Please click inside Portugal.';
    case 'no_fire': return 'No active fire, so there is nothing to flee from.';
    case 'preparing': return `Preparing road data for this area (first time only, can take several minutes): ${r.ready} of ${r.total} map tiles ready.`;
    default: return 'Route not available.';
  }
}
