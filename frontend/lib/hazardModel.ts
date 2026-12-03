// Gemeinsamer Datenvertrag (HazardModel) fürs Frontend, entspricht backend/app/schema.py.
export type EventType = 'fire' | 'earthquake' | 'storm' | 'flood';
export type PlaceStatus = 'ok' | 'tight' | 'dead_end' | 'unknown';

// GeoJSON-Form, wie sie das Backend liefert
export type Geometry = { type: string; coordinates: unknown };

export interface HazardEvent {
  id: string;
  type: EventType;
  lat: number;
  lon: number;
  severity: number;
  ts: string; // ISO, UTC
  valid_until: string; // ISO, UTC
  source: string;
  props: Record<string, unknown>;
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

export interface Report {
  text: string;
  source: 'ai' | 'fallback';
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

export interface HazardModel {
  events: HazardEvent[];
  zones: Zone[];
  protected_alerts: ProtectedAlert[];
  routes: Route[];
  warnings: PlaceWarning[];
}
