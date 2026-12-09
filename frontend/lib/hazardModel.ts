// Gemeinsamer Datenvertrag (HazardModel) fürs Frontend, entspricht backend/app/schema.py.
export type EventType = 'fire' | 'earthquake' | 'storm' | 'flood' | 'temperature';
export type PlaceStatus = 'ok' | 'tight' | 'dead_end' | 'unknown';

// GeoJSON-Form
export type Geometry = { type: string; coordinates: unknown };

// Gleich wie im Backend
export interface HazardEvent {
  id: string;
  type: EventType;
  lat: number;
  lon: number;
  severity: number;
  ts: string;
  valid_until: string;
  source: string;
  props: Record<string, unknown>;
  minor: boolean;
}

export interface Zone {
  cluster: string;
  hours: number;
  band: 'core' | 'possible';
  geometry: Geometry;
  wind_kmh: number | null;
  wind_from: number | null;
  estimate: true;
}

export interface ProtectedAlert {
  cluster: string;
  area_code: string;
  area_name: string;
  hours: number;
  estimate: true;
}

export interface Route {
  state: 'ok' | 'safe' | 'dead_end' | 'no_roads' | 'unavailable' | 'outside' | 'no_fire';
  minutes: number | null;
  slack_min: number | null;
  fire_km: number | null;
  line: Geometry | null;
  estimate: true;
}

export interface PlaceWarning {
  name: string;
  lat: number;
  lon: number;
  status_now: PlaceStatus;
  by_hour: Record<number, PlaceStatus>;
  latest_departure_h: number | null;
  leave_by: string | null;
  level: 'red' | 'orange' | 'green' | 'unknown';
  estimate: true;
}

export interface Focus {
  lat: number;
  lon: number;
}

export interface Answer {
  text: string;
  source: 'ai' | 'fallback';
  estimate: true;
  focus: Focus[];
}

// Gesamter Datenvertrag
export interface HazardModel {
  events: HazardEvent[];
  zones: Zone[];
  protected_alerts: ProtectedAlert[];
  routes: Route[];
  warnings: PlaceWarning[];
}

// Prüfung eines alten Brandes
export interface ValidationCase {
  id: string;
  name: string;
  start: string;
  lat: number;
  lon: number;
  hours: number;
  wind_kmh: number;
  wind_from: number;
  real_km2: number;
  estimate_km2: number;
  covered_pct: number;
  unburnt_pct: number;
  real: Geometry;
  modeled: Geometry;
  modeled_likely: Geometry;
  source: string;
  estimate: true;
}

// Durchschnitt über viele Brände
export interface BenchmarkSummary {
  n: number;
  wind: string;
  covered_pct: number;
  unburnt_pct: number;
  iou_pct: number;
  estimate: true;
}

export interface Validation {
  available: boolean;
  cases: ValidationCase[];
  summary?: BenchmarkSummary | null;
}
