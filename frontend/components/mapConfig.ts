// Gemeinsame Konstanten, Typen und Hilfsfunktionen für die Karte und die Seitenleiste.
export const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

// Gebiet (west, süd, ost, nord), gleich wie BBOX_SEA im Backend
export const AREA = [-13.0, 35.0, -5.5, 43.0];
// Festland, bestimmt den kleinsten erlaubten Zoom
export const LAND: [[number, number], [number, number]] = [[-9.6, 36.9], [-6.1, 42.2]];

export const HOURS = [0, 3, 6, 12];
export const HOUR_LABELS = ['Now', '+3 h', '+6 h', '+12 h'];

export type Species = { name: string; sightings: number; category: string };
export type WildlifeZone = { cluster: string; hours: number; level: string; incomplete: boolean;
  areas: string[]; species: Species[] };
export type Wildlife = { available: boolean; level: string; incomplete: boolean;
  zones: WildlifeZone[] };
export type Refuge = { cluster: string; code?: string; name: string; distance_km: number;
  bearing_deg: number; line: object };
export type Place = { name: string; lon: number; lat: number; status_now: string;
  latest_departure_h: number | null };
export type HabitatInfo = { available: boolean; done: number; total: number; filling: boolean;
  species: Species[] };

export type Toggles = {
  fire: boolean; quake: boolean; storm: boolean; group: boolean;
  forecast: boolean; escape: boolean; warn: boolean;
  alerts: boolean; habitat: boolean; protectedAreas: boolean;
};
// Live-Ereignisse, Gruppieren und der automatische Tier-Alarm sind an, alle Zusatz-Ebenen aus
export const DEFAULT_ON: Toggles = {
  fire: true, quake: true, storm: true, group: true, alerts: true,
  forecast: false, escape: false, warn: false, habitat: false, protectedAreas: false,
};

export const EVENT_TYPES: { id: string; key: 'fire' | 'quake' | 'storm'; color: string;
  label: string; short: string }[] = [
  { id: 'fire', key: 'fire', color: '#e8590c', label: 'Wildfire hotspots (satellite)', short: 'Wildfire hotspot' },
  { id: 'earthquake', key: 'quake', color: '#1c7ed6', label: 'Earthquakes', short: 'Earthquake' },
  { id: 'storm', key: 'storm', color: '#7048e8', label: 'Storm alerts (GDACS)', short: 'Storm alert' },
];

export const LEVELS = [
  { id: 'low', label: 'No protected area hit', color: '#adb5bd' },
  { id: 'critical', label: 'Protected area hit', color: '#f76707' },
  { id: 'highly_critical', label: 'High danger', color: '#c92a2a' },
];
export const LEVEL_LABEL: Record<string, string> = Object.fromEntries(
  [...LEVELS.map((l) => [l.id, l.label]), ['unknown', 'Unknown']]);
export const CATEGORY_LABEL: Record<string, string> = {
  CR: 'critically endangered', EN: 'endangered', VU: 'vulnerable' };
export const HAB_COLOR = '#c92a2a';
export const PROTECTED_COLOR = '#2b8a3e';

export const PLACE_COLOR: Record<string, string> = {
  dead_end: '#c92a2a', tight: '#f76707', ok: '#2b8a3e', unknown: '#868e96' };
export const PLACE_LABEL: Record<string, string> = {
  dead_end: 'May be cut off', tight: 'Escape is tight', ok: 'Escape open', unknown: 'Unknown' };
export const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];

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
