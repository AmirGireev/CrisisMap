// Live-Karte von Portugal mit Ereignissen, Prognose, Schutzgebieten, Fluchtrouten, Orts-Warnungen, Simulation und KI-Assistent.
'use client';
import { useEffect, useRef, useState } from 'react';
import {
  AttributionControl, Map as MapLibreMap, Popup, setWorkerUrl, type GeoJSONSource, type MapGeoJSONFeature, type PointLike,
} from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import LayerPanel from './LayerPanel';
import SummaryPanel from './SummaryPanel';
import MapCards from './MapCards';
import StatusBar from './StatusBar';
import WindFlow from './WindFlow';
import { centroid, withExtras } from './zoneShapes';
import { FAR_LINE, FAR_OPACITY, OUTLINE, OUTLINE_WIDTH, OUTSIDE_WATER, loadMapStyle } from './mapTheme';
import {
  API, DEFAULT_ON, aiEnabled, EVENT_TYPES, HOURS, LAND, PLACE_COLOR, PLACE_LABEL, PROTECTED_COLOR, REPLAY_HOURS, ROUTE_COLOR,
  MAX_TEST_FIRES, SIM_SPEED, SIM_TURN, STALE_MIN, fc, fullTime, groupEvents, hasStormInfo, isOneOff, leaveText, placeName,
  replayLabel, ZONE_FILLS, stormInfo, timeAgo, uniqueAlerts, VALIDATION_REAL,
  type AiEvent, type EventGroup, type EventItem, type EventLayerType, type Place, type ProtectedInfo, type RouteInfo, type SimResult,
  type TestFire, type Toggles, type WarningsResult, type WindSource,
} from './mapConfig';
import type { BenchmarkSummary, Focus, ProtectedAlert, Validation, ValidationCase } from '../lib/hazardModel';

// Worker-Datei
setWorkerUrl(new URL('maplibre-gl/dist/maplibre-gl-worker.mjs', import.meta.url).href);

type LngLat = { lng: number; lat: number };
// Klick-Radius
const PICK_RADIUS = 12;
type EventProps = { type: string; severity: number; ts: string; source: string;
  props: unknown; near: unknown; ended_ts?: string; minor?: boolean; id?: string };
type RawEvent = { type?: string; geometry: { type?: string; coordinates: number[] }; properties: Record<string, unknown> };

// Ebenen-Namen
const GROUPED_SUFFIXES = ['cluster', 'count', 'point', 'glow', 'pulse'];
const RAW_SUFFIXES = ['raw', 'rawglow', 'rawpulse'];
// Frische Punkte
const FRESH = ['<', ['coalesce', ['get', 'life'], 1], 0.5];
const IS_LINE = ['==', ['geometry-type'], 'LineString'];
const IS_POINT = ['==', ['geometry-type'], 'Point'];
const IS_END = ['has', 'end'];
const HIDDEN = { visibility: 'none' } as const;
const VALIDATION_LAYERS = ['validation-real', 'validation-real-line', ...ZONE_FILLS.map(([id]) => `validation-${id}`),
  'validation-model-line',
  'validation-start'];

type RawSet = { active: RawEvent[]; ended: RawEvent[] };

const evId = (t: EventLayerType, suffix: string) => `ev-${t.id}-${suffix}`;
const visibility = (show: boolean) => (show ? 'visible' : 'none');

function setSourceData(map: MapLibreMap, id: string, data: Parameters<GeoJSONSource['setData']>[0]) {
  (map.getSource(id) as GeoJSONSource).setData(data);
}

function pointFeature(lon: number, lat: number) {
  return { type: 'Feature', properties: {}, geometry: { type: 'Point', coordinates: [lon, lat] } };
}

function setVisible(map: MapLibreMap, ids: string[], show: boolean) {
  for (const id of ids) map.setLayoutProperty(id, 'visibility', visibility(show));
}

function featuresAt(map: MapLibreMap, point: PointLike, ids: string[]): MapGeoJSONFeature[] {
  return map.queryRenderedFeatures(point, { layers: ids.filter((id) => map.getLayer(id)) });
}

type PopSpec = { accent: string; title: string; sub?: string; tag?: string; big?: string; unit?: string;
  level?: string; tone?: string; lead?: string; rows?: [string, string][]; note?: string;
  action?: { label: string; run: () => void } };

const LEVEL_COLOR: Record<string, string> = { yellow: '#ffd43b', orange: '#ff922b', red: '#ff6b6b' };

// Klick-Fenster bauen
function popupBox(s: PopSpec): HTMLElement {
  const box = document.createElement('div');
  box.className = 'cm-pop';
  box.style.setProperty('--accent', s.accent);
  const head = document.createElement('div');
  head.className = 'cm-pop-head';
  head.append(textEl('span', '', 'cm-pop-dot'));
  const names = document.createElement('div');
  names.className = 'cm-pop-names';
  names.append(textEl('strong', s.title, 'cm-pop-title'));
  if (s.sub) names.append(textEl('div', s.sub, 'cm-pop-type'));
  head.append(names);
  if (s.tag) head.append(textEl('span', s.tag, 'cm-pop-tag'));
  box.append(head);
  const body = document.createElement('div');
  body.className = 'cm-pop-body';
  if (s.big) {
    const big = textEl('div', s.big, s.level ? 'cm-pop-big cm-pop-big-level' : 'cm-pop-big');
    if (s.level || s.tone) big.style.color = LEVEL_COLOR[s.level ?? s.tone ?? ''] ?? '';
    if (s.unit) big.append(textEl('span', s.unit));
    body.append(big);
  }
  if (s.lead) body.append(textEl('div', s.lead, 'cm-pop-lead'));
  for (const [label, value] of s.rows ?? []) {
    const row = document.createElement('div');
    row.className = 'cm-pop-row';
    row.append(textEl('span', label), textEl('b', value));
    body.append(row);
  }
  if (s.note) body.append(textEl('div', s.note, 'cm-pop-note'));
  if (s.action) {
    const button = textEl('button', s.action.label, 'cm-pop-action');
    button.addEventListener('click', s.action.run);
    body.append(button);
  }
  box.append(body);
  return box;
}

function showPopup(map: MapLibreMap, lngLat: LngLat, spec: PopSpec) {
  const popup = new Popup({ maxWidth: '300px' }).setLngLat(lngLat);
  if (spec.action) {
    const run = spec.action.run;
    spec = { ...spec, action: { ...spec.action, run: () => { run(); popup.remove(); } } };
  }
  popup.setDOMContent(popupBox(spec)).addTo(map);
}

// Quellenangabe
function collapseAttribution(map: MapLibreMap) {
  const box = map.getContainer().querySelector('.maplibregl-ctrl-attrib');
  box?.removeAttribute('open');
  box?.classList.remove('maplibregl-compact-show');
}

function addCollapsedAttribution(map: MapLibreMap) {
  map.addControl(new AttributionControl({ compact: true }));
  collapseAttribution(map);
  map.once('load', () => collapseAttribution(map));
  map.once('idle', () => collapseAttribution(map));
}

function asObject(value: unknown): Record<string, unknown> {
  try {
    const v = typeof value === 'string' ? JSON.parse(value) : value;
    return v && typeof v === 'object' ? (v as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

function textEl(tag: string, content: string, className?: string): HTMLElement {
  const el = document.createElement(tag);
  el.textContent = content;
  if (className) el.className = className;
  return el;
}

const STRENGTH_LABEL: Record<string, string> = { fire: 'MW fire power', earthquake: 'magnitude' };

function quakeLevel(mag: number): string {
  if (mag < 2.5) return 'yellow';
  if (mag <= 4) return 'orange';
  return 'red';
}

// Name fürs Ereignis
function eventLabel(p: EventProps, lat: number, lon: number): string {
  const t = EVENT_TYPES.find((x) => x.id === p.type);
  const extra = asObject(p.props);
  if (hasStormInfo(p.type)) {
    const s = stormInfo(extra, lat, lon);
    return `${s.kind}, ${s.where}`;
  }
  if (p.type === 'earthquake') return `Earthquake, magnitude ${Number(p.severity).toFixed(1)}`;
  const near = asObject(p.near);
  return typeof near.name === 'string' ? `${t?.short ?? 'Event'} near ${near.name}` : (t?.short ?? 'Event');
}

// Ereignis-Fenster
function showEventPopup(map: MapLibreMap, lngLat: LngLat, p: EventProps, onAsk?: (ev: AiEvent) => void) {
  const t = EVENT_TYPES.find((x) => x.id === p.type);
  const extra = asObject(p.props);
  const near = asObject(p.near);
  const storm = hasStormInfo(p.type) ? stormInfo(extra, lngLat.lat, lngLat.lng) : null;
  let where = placeName(extra) ?? '';
  if (storm) where = storm.where;
  else if (typeof near.name === 'string') where = `Near ${near.name}`;
  const accent = t?.color ?? '#868e96';
  const quake = p.type === 'earthquake';
  const mag = Number(p.severity);

  const isTest = extra.test === true;
  const ask = onAsk && p.id && aiEnabled()
    ? { label: 'Ask AI about this', run: () => onAsk({ id: p.id as string, type: p.type,
      label: isTest ? 'Test fire' : eventLabel(p, lngLat.lat, lngLat.lng), lng: lngLat.lng, lat: lngLat.lat,
      ...(isTest ? { test: true } : {}) }) }
    : undefined;
  if (isTest) {
    showPopup(map, lngLat, { accent, title: 'Test fire', sub: 'Only visible to you, gone on reload', tag: 'Test',
      note: 'Not a real fire.', action: ask });
    return;
  }
  const endedAt = typeof p.ended_ts === 'string' && !isOneOff(p.type) ? p.ended_ts : null;
  const rows: [string, string][] = endedAt
    ? [['Ended', timeAgo(endedAt)], ['Started', fullTime(p.ts)], ['Ended at', fullTime(endedAt)]]
    : [['Detected', timeAgo(p.ts)], ['Time', fullTime(p.ts)]];
  if (typeof near.km === 'number') rows.push([`Distance to ${near.name}`, `${near.km} km`]);
  rows.push(['Source', String(p.source)]);
  showPopup(map, lngLat, {
    accent, title: storm ? storm.kind : (t?.short ?? p.type), sub: where || undefined, action: ask,
    tag: endedAt ? 'Ended' : p.minor ? 'Minor' : undefined,
    big: storm ? storm.strength : Number(p.severity).toFixed(1),
    unit: storm ? undefined : (STRENGTH_LABEL[p.type] ?? 'strength'),
    level: storm ? String(extra.alert ?? '').toLowerCase() || 'none' : undefined,
    tone: quake ? quakeLevel(mag) : undefined, rows });
}

async function zoomIntoCluster(map: MapLibreMap, f: MapGeoJSONFeature) {
  const src = map.getSource(f.source) as GeoJSONSource;
  const zoom = await src.getClusterExpansionZoom(f.properties.cluster_id);
  map.easeTo({ center: (f.geometry as unknown as { coordinates: [number, number] }).coordinates,
    zoom: Math.min(zoom + 0.5, 12) });
}

// Kamera begrenzen
function limitCamera(map: MapLibreMap) {
  map.on('move', () => {
    const c = map.getCenter();
    const lng = Math.min(Math.max(c.lng, LAND[0][0]), LAND[1][0]);
    const lat = Math.min(Math.max(c.lat, LAND[0][1]), LAND[1][1]);
    if (lng !== c.lng || lat !== c.lat) map.setCenter([lng, lat]);
  });
  const limitZoom = () => {
    const cam = map.cameraForBounds(LAND, { padding: 40 });
    if (cam?.zoom !== undefined && Number.isFinite(cam.zoom)) map.setMinZoom(Math.max(4, cam.zoom - 0.3));
  };
  limitZoom();
  map.on('load', limitZoom);
  map.on('resize', limitZoom);
}

function addMask(map: MapLibreMap) {
  const layers = map.getStyle().layers;
  const firstSymbol = layers.findIndex((l) => l.type === 'symbol');
  const firstId = layers[firstSymbol].id;
  map.addSource('mask', { type: 'geojson', data: '/portugal-mask.geojson' });
  map.addLayer({ id: 'mask', type: 'fill', source: 'mask', paint: {
    'fill-color': OUTSIDE_WATER, 'fill-opacity': 1 } }, firstId);
  // Ebenen verschieben
  for (const l of layers.slice(firstSymbol)) {
    if (l.type !== 'symbol' && !/^boundary/.test(l.id)) map.moveLayer(l.id, 'mask');
  }
  // Küstenlinien
  map.addSource('coast', { type: 'geojson', data: '/portugal-coast.geojson' });
  const line = { 'line-cap': 'round', 'line-join': 'round' } as const;
  map.addLayer({ id: 'coast-far', type: 'line', source: 'coast', filter: ['==', ['get', 'own'], 0], layout: line,
    paint: { 'line-color': FAR_LINE, 'line-opacity': FAR_OPACITY, 'line-width': 1 } }, 'boundary_3');
  map.addLayer({ id: 'coast-pt', type: 'line', source: 'coast', filter: ['==', ['get', 'own'], 1], layout: line,
    paint: { 'line-color': OUTLINE, 'line-width': OUTLINE_WIDTH as never } }, 'boundary_3');
  const labels = layers.filter((l) => l.type === 'symbol').map((l) => l.id);
  setVisible(map, labels, false);
  fetch('/portugal-area.geojson').then((r) => r.json()).then((area) => {
    const within = ['within', area.geometry];
    for (const id of labels) {
      const old = map.getFilter(id);
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      map.setFilter(id, (old ? ['all', old, within] : within) as any);
      map.setLayoutProperty(id, 'visibility', 'visible');
    }
  }).catch(() => {});
}

function addHatchImage(map: MapLibreMap) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 32;
  const g = canvas.getContext('2d')!;
  g.fillStyle = 'rgba(27, 122, 58, 0.12)';
  g.fillRect(0, 0, 32, 32);
  g.strokeStyle = 'rgba(27, 122, 58, 0.6)';
  g.lineWidth = 2.5;
  g.beginPath();
  g.moveTo(0, 32);
  g.lineTo(32, 0);
  g.stroke();
  map.addImage('protected-hatch', g.getImageData(0, 0, 32, 32), { pixelRatio: 2 });
}

function addArrowImage(map: MapLibreMap) {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 28;
  const g = canvas.getContext('2d')!;
  g.fillStyle = '#fff';
  g.strokeStyle = '#1b5e2c';
  g.lineWidth = 2;
  g.lineJoin = 'round';
  g.beginPath();
  g.moveTo(5, 6);
  g.lineTo(22, 14);
  g.lineTo(5, 22);
  g.lineTo(10, 14);
  g.closePath();
  g.fill();
  g.stroke();
  map.addImage('route-arrow', g.getImageData(0, 0, 28, 28), { pixelRatio: 2 });
}

// Zusatz-Ebenen
function addOverlayLayers(map: MapLibreMap) {
  addHatchImage(map);
  addArrowImage(map);
  // Echte und berechnete Fläche
  for (const id of ['validation-real', 'validation-model', 'validation-zones', 'validation-start']) map.addSource(id, { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'validation-real', type: 'fill', source: 'validation-real', layout: HIDDEN,
    paint: { 'fill-color': VALIDATION_REAL, 'fill-opacity': 0.5 } });
  map.addLayer({ id: 'validation-real-line', type: 'line', source: 'validation-real', layout: HIDDEN,
    paint: { 'line-color': '#212529', 'line-width': 1.6 } });
  // Zonen wie im Forecast
  for (const [id, color, opacity] of ZONE_FILLS) {
    map.addLayer({ id: `validation-${id}`, type: 'fill', source: 'validation-zones', layout: HIDDEN,
      filter: ['==', ['get', 'band'], id.replace('zones-', '')],
      paint: { 'fill-color': color, 'fill-opacity': opacity } });
  }
  map.addLayer({ id: 'validation-model-line', type: 'line', source: 'validation-model', layout: HIDDEN,
    paint: { 'line-color': '#d6336c', 'line-width': 1.4, 'line-opacity': 0.85, 'line-dasharray': [3, 2] } });
  map.addLayer({ id: 'validation-start', type: 'circle', source: 'validation-start', layout: HIDDEN,
    paint: { 'circle-radius': 5, 'circle-color': '#fff', 'circle-stroke-color': '#212529', 'circle-stroke-width': 2 } });
  map.addSource('protected', { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'protected-fill', type: 'fill', source: 'protected', layout: HIDDEN,
    paint: { 'fill-pattern': 'protected-hatch' } });
  map.addLayer({ id: 'protected-line', type: 'line', source: 'protected', layout: HIDDEN,
    paint: { 'line-color': PROTECTED_COLOR, 'line-width': 1.5, 'line-opacity': 0.9 } });

  map.addSource('zones', { type: 'geojson', data: fc([]) });
  map.addSource('zone-outlines', { type: 'geojson', data: fc([]) });
  for (const [id, color, opacity] of ZONE_FILLS) {
    map.addLayer({ id, type: 'fill', source: 'zones', layout: HIDDEN,
      paint: { 'fill-color': color, 'fill-opacity': opacity } });
  }
  map.addLayer({ id: 'zone-outline', type: 'line', source: 'zone-outlines', layout: HIDDEN,
    paint: { 'line-color': '#d6336c', 'line-width': 1.4, 'line-opacity': 0.85, 'line-dasharray': [3, 2] } });
  map.addLayer({ id: 'zone-labels', type: 'symbol', source: 'zone-outlines',
    layout: { ...HIDDEN, 'symbol-placement': 'line', 'symbol-spacing': 420, 'text-field': ['get', 'label'],
      'text-font': ['Noto Sans Bold'], 'text-size': 11.5, 'text-letter-spacing': 0.04 } as never,
    paint: { 'text-color': '#b02a52', 'text-halo-color': '#ffffff', 'text-halo-width': 2 } });

  map.addSource('sim-zones', { type: 'geojson', data: fc([]) });
  map.addSource('sim-old', { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'sim-possible', type: 'fill', source: 'sim-zones', layout: HIDDEN,
    paint: { 'fill-color': '#fa5252', 'fill-opacity': 0.2 } });
  map.addLayer({ id: 'sim-core', type: 'fill', source: 'sim-zones', layout: HIDDEN,
    paint: { 'fill-color': '#e03131', 'fill-opacity': 0.34 } });
  map.addLayer({ id: 'sim-old', type: 'line', source: 'sim-old', layout: HIDDEN,
    paint: { 'line-color': '#343a40', 'line-width': 2, 'line-opacity': 0.9, 'line-dasharray': [3, 2] } });

  const roundLine = { 'line-cap': 'round', 'line-join': 'round' } as const;
  map.addSource('route', { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'route-casing', type: 'line', source: 'route', filter: IS_LINE as never,
    layout: roundLine, paint: { 'line-color': '#fff', 'line-width': 9 } });
  map.addLayer({ id: 'route-line', type: 'line', source: 'route', filter: IS_LINE as never,
    layout: roundLine, paint: { 'line-color': ROUTE_COLOR, 'line-width': 5 } });
  map.addLayer({ id: 'route-dash', type: 'line', source: 'route', filter: IS_LINE as never,
    layout: { 'line-cap': 'butt' }, paint: { 'line-color': '#d3f9d8', 'line-width': 2, 'line-dasharray': [0, 4, 3] } });
  map.addLayer({ id: 'route-arrows', type: 'symbol', source: 'route', filter: IS_LINE as never,
    layout: { 'symbol-placement': 'line', 'symbol-spacing': 70, 'icon-image': 'route-arrow', 'icon-size': 0.7,
      'icon-allow-overlap': true } });
  map.addLayer({ id: 'route-start', type: 'circle', source: 'route',
    filter: ['all', IS_POINT, ['!', IS_END]] as never,
    paint: { 'circle-radius': 7, 'circle-color': '#8d5524', 'circle-stroke-color': '#fff',
      'circle-stroke-width': 2 } });
  map.addLayer({ id: 'route-end', type: 'circle', source: 'route', filter: ['all', IS_POINT, IS_END] as never,
    paint: { 'circle-radius': 7, 'circle-color': ROUTE_COLOR, 'circle-stroke-color': '#fff',
      'circle-stroke-width': 2 } });

  map.addSource('summary-spot', { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'summary-spot', type: 'circle', source: 'summary-spot', paint: {
    'circle-radius': 8, 'circle-color': '#8d5524', 'circle-opacity': 0.25, 'circle-stroke-color': '#8d5524',
    'circle-stroke-width': 3 } });

  map.addSource('places', { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'places', type: 'circle', source: 'places', layout: HIDDEN,
    paint: { 'circle-radius': 6, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5,
      'circle-color': ['match', ['get', 'level'], 'red', PLACE_COLOR.red,
        'orange', PLACE_COLOR.orange, 'green', PLACE_COLOR.green, PLACE_COLOR.unknown] } });
}

// Ereignis-Ebenen
function addEventLayers(map: MapLibreMap, t: EventLayerType) {
  const grp = evId(t, 'grp');
  const raw = evId(t, 'raw');
  map.addSource(grp, { type: 'geojson', data: fc([]), cluster: true, clusterRadius: 45, clusterMaxZoom: 9 });
  map.addSource(raw, { type: 'geojson', data: fc([]) });

  const radius = ['interpolate', ['linear'], ['get', 'severity'], 0, 4, 10, 12];
  const fade = ['interpolate', ['linear'], ['coalesce', ['get', 'life'], 0], 0, 0.95, 1, 0.4];
  const pointPaint = {
    'circle-radius': radius, 'circle-color': t.color, 'circle-opacity': fade,
    'circle-stroke-color': '#fff', 'circle-stroke-width': 1 } as never;
  const glowPaint = {
    'circle-radius': ['*', radius, 2.2], 'circle-color': t.color, 'circle-blur': 1,
    'circle-opacity': ['*', fade, 0.35] } as never;
  const pulsePaint = { 'circle-radius': 8, 'circle-color': t.color, 'circle-opacity': 0 } as never;
  const isCluster = ['has', 'point_count'];
  const unclustered = ['!', isCluster];

  map.addLayer({ id: evId(t, 'cluster'), type: 'circle', source: grp, filter: isCluster as never,
    paint: { 'circle-color': t.color, 'circle-opacity': 0.88, 'circle-stroke-color': '#fff',
      'circle-stroke-width': 2,
      'circle-radius': ['step', ['get', 'point_count'], 13, 10, 17, 50, 22, 200, 28] } });
  map.addLayer({ id: evId(t, 'count'), type: 'symbol', source: grp, filter: isCluster as never,
    layout: { 'text-field': ['get', 'point_count_abbreviated'], 'text-size': 12,
      'text-font': ['Noto Sans Bold'], 'text-allow-overlap': true },
    paint: { 'text-color': '#fff' } });
  map.addLayer({ id: evId(t, 'glow'), type: 'circle', source: grp,
    filter: unclustered as never, paint: glowPaint });
  map.addLayer({ id: evId(t, 'pulse'), type: 'circle', source: grp,
    filter: ['all', unclustered, FRESH] as never, paint: pulsePaint });
  map.addLayer({ id: evId(t, 'point'), type: 'circle', source: grp,
    filter: unclustered as never, paint: pointPaint });
  map.addLayer({ id: evId(t, 'rawglow'), type: 'circle', source: raw, layout: HIDDEN, paint: glowPaint });
  map.addLayer({ id: evId(t, 'rawpulse'), type: 'circle', source: raw, layout: HIDDEN,
    filter: FRESH as never, paint: pulsePaint });
  map.addLayer({ id: raw, type: 'circle', source: raw, layout: HIDDEN, paint: pointPaint });
}

// Beendete Ereignisse
const endedId = (t: EventLayerType, suffix: string) => `ended-${t.id}-${suffix}`;

function addEndedLayers(map: MapLibreMap, t: EventLayerType) {
  const grp = endedId(t, 'grp');
  const raw = endedId(t, 'raw');
  map.addSource(grp, { type: 'geojson', data: fc([]), cluster: true, clusterRadius: 45, clusterMaxZoom: 9 });
  map.addSource(raw, { type: 'geojson', data: fc([]) });
  const ring = { 'circle-radius': 7, 'circle-color': t.color, 'circle-opacity': 0.1, 'circle-stroke-color': t.color,
    'circle-stroke-width': 2, 'circle-stroke-opacity': 0.85 } as never;
  const isCluster = ['has', 'point_count'];
  map.addLayer({ id: endedId(t, 'cluster'), type: 'circle', source: grp, filter: isCluster as never, paint: {
    'circle-radius': ['step', ['get', 'point_count'], 13, 10, 17, 50, 22, 200, 28], 'circle-color': t.color,
    'circle-opacity': 0.12, 'circle-stroke-color': t.color, 'circle-stroke-width': 2, 'circle-stroke-opacity': 0.85 } });
  map.addLayer({ id: endedId(t, 'count'), type: 'symbol', source: grp, filter: isCluster as never,
    layout: { 'text-field': ['get', 'point_count_abbreviated'], 'text-size': 12, 'text-font': ['Noto Sans Bold'],
      'text-allow-overlap': true }, paint: { 'text-color': t.color } });
  map.addLayer({ id: endedId(t, 'point'), type: 'circle', source: grp, filter: ['!', isCluster] as never, paint: ring });
  map.addLayer({ id: raw, type: 'circle', source: raw, layout: HIDDEN, paint: ring });
}

const PING_IDS = ['focus-ping-a', 'focus-ping-b'];
const PING_MS = 4000;

function addPingLayers(map: MapLibreMap) {
  map.addSource('focus-ping', { type: 'geojson', data: fc([]) });
  for (const id of PING_IDS) {
    map.addLayer({ id, type: 'circle', source: 'focus-ping', paint: {
      'circle-radius': 10, 'circle-color': '#8d5524', 'circle-opacity': 0, 'circle-stroke-color': '#8d5524',
      'circle-stroke-width': 3, 'circle-stroke-opacity': 0, 'circle-pitch-alignment': 'map' } });
  }
}

// Ping-Ringe
function startPing(map: MapLibreMap): () => void {
  const paint = (id: string, radius: number, fade: number) => {
    map.setPaintProperty(id, 'circle-radius', radius);
    map.setPaintProperty(id, 'circle-opacity', fade * 0.18);
    map.setPaintProperty(id, 'circle-stroke-opacity', fade);
  };
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    paint(PING_IDS[0], 22, 0.8);
    const t = setTimeout(() => paint(PING_IDS[0], 22, 0), PING_MS);
    return () => clearTimeout(t);
  }
  const begin = performance.now();
  let raf = 0;
  const tick = (now: number) => {
    const elapsed = now - begin;
    PING_IDS.forEach((id, i) => {
      if (elapsed >= PING_MS) return paint(id, 10, 0);
      const p = ((elapsed + i * 600) % 1800) / 1800;
      paint(id, 10 + p * 34, (1 - p) * 0.9);
    });
    if (elapsed < PING_MS) raf = requestAnimationFrame(tick);
  };
  raf = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(raf);
}

// Puls-Animation
function startPulse(map: MapLibreMap): () => void {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return () => {};
  const ids = EVENT_TYPES.flatMap((t) => [evId(t, 'pulse'), evId(t, 'rawpulse')]);
  let raf = 0;
  let last = 0;
  const tick = (now: number) => {
    raf = requestAnimationFrame(tick);
    if (now - last < 50) return;
    last = now;
    const p = (now % 2400) / 2400;
    for (const id of ids) {
      map.setPaintProperty(id, 'circle-radius', 7 + p * 20);
      map.setPaintProperty(id, 'circle-opacity', (1 - p) * 0.55);
    }
  };
  raf = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(raf);
}

// Fließende Route
function startRouteFlow(map: MapLibreMap, hasRoute: () => boolean): () => void {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    map.setLayoutProperty('route-dash', 'visibility', 'none');
    return () => {};
  }
  const steps = [[0, 4, 3], [0.5, 4, 2.5], [1, 4, 2], [1.5, 4, 1.5], [2, 4, 1], [2.5, 4, 0.5], [3, 4, 0],
    [0, 0.5, 3, 3.5], [0, 1, 3, 3], [0, 1.5, 3, 2.5], [0, 2, 3, 2], [0, 2.5, 3, 1.5], [0, 3, 3, 1], [0, 3.5, 3, 0.5]];
  let raf = 0;
  let last = -1;
  const tick = (now: number) => {
    raf = requestAnimationFrame(tick);
    const i = Math.floor(now / 70) % steps.length;
    if (i === last || !hasRoute()) return;
    last = i;
    map.setPaintProperty('route-dash', 'line-dasharray', steps[i]);
  };
  raf = requestAnimationFrame(tick);
  return () => cancelAnimationFrame(raf);
}

const testPoints = (list: TestFire[]) => list.map(({ lat, lon }) => ({ lat, lon }));

// Test-Brand als Punkt
function testFeature(t: TestFire): RawEvent {
  return { type: 'Feature', geometry: { type: 'Point', coordinates: [t.lon, t.lat] },
    properties: { id: t.id, type: 'fire', severity: 20, ts: t.at, source: 'Test fire, only visible to you',
      props: { test: true }, near: null, life: 0, valid_until: '9999-01-01T00:00:00Z' } };
}

// Lage zu einem Zeitpunkt
function showEvents(map: MapLibreMap, raw: RawSet, tests: TestFire[], hoursAgo: number) {
  const at = Date.now() - hoursAgo * 3_600_000;
  const dots: Record<string, object[]> = {};
  const rings: Record<string, object[]> = {};
  const add = (list: Record<string, object[]>, type: string, f: object) => (list[type] ??= []).push(f);
  for (const f of [...raw.active, ...raw.ended]) {
    const { ended_ts: endedTs, ...p } = f.properties;
    const a = Date.parse(String(p.ts)), b = Date.parse(String(p.valid_until));
    if (hoursAgo > 0 && a > at) continue;
    const end = endedTs ? Date.parse(String(endedTs)) : b;
    if (hoursAgo > 0 ? at < end : !endedTs) {
      add(dots, String(p.type), { ...f, properties: { ...p, life: b > a ? Math.min(Math.max((at - a) / (b - a), 0), 1) : 0 } });
    } else {
      add(rings, String(p.type), f);
    }
  }
  for (const t of tests) if (hoursAgo <= 0 || Date.parse(t.at) <= at) add(dots, 'fire', testFeature(t));
  for (const t of EVENT_TYPES) {
    setSourceData(map, evId(t, 'grp'), fc(dots[t.id] ?? []));
    setSourceData(map, evId(t, 'raw'), fc(dots[t.id] ?? []));
    setSourceData(map, endedId(t, 'grp'), fc(rings[t.id] ?? []));
    setSourceData(map, endedId(t, 'raw'), fc(rings[t.id] ?? []));
  }
}

function toItem(f: RawEvent, ended: boolean): EventItem {
  const p = f.properties;
  const [lon, lat] = f.geometry.coordinates;
  const props = (p.props ?? {}) as Record<string, unknown>;
  const storm = hasStormInfo(p.type) ? stormInfo(props, lat, lon) : null;
  return { id: String(p.id), type: String(p.type), lon, lat, severity: Number(p.severity), ts: String(p.ts),
    near: (p.near ?? null) as EventItem['near'],
    place: storm ? storm.title : (placeName(props) ?? ''), detail: storm?.strength,
    ended: ended ? String(p.ended_ts) : undefined };
}

const minorQuery = (minor: boolean) => (minor ? '?minor=true' : '');

// Ereignisse holen
async function loadEvents(minor: boolean):
  Promise<{ counts: Record<string, number>; items: EventItem[]; raw: RawSet; ended: EventItem[] }> {
  const res = await fetch(`${API}/events${minorQuery(minor)}`);
  if (!res.ok) throw new Error(String(res.status));
  const active: RawEvent[] = (await res.json()).features;
  const ended = await loadEnded(minor);
  const counts: Record<string, number> = {};
  for (const t of EVENT_TYPES) counts[t.id] = active.filter((f) => f.properties.type === t.id).length;
  return { counts, items: active.map((f) => toItem(f, false)), raw: { active, ended }, ended: ended.map((f) => toItem(f, true)) };
}

async function loadEnded(minor: boolean): Promise<RawEvent[]> {
  try {
    const res = await fetch(`${API}/events/ended${minorQuery(minor)}`);
    return res.ok ? (await res.json()).features : [];
  } catch {
    return [];
  }
}

// Hauptkomponente
export default function HazardMap() {
  const ref = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  const [revealed, setRevealed] = useState(false);
  const [on, setOn] = useState<Toggles>(DEFAULT_ON);
  const [open, setOpen] = useState(true);
  const [reachable, setReachable] = useState<boolean | null>(null);
  const [lastCheck, setLastCheck] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [events, setEvents] = useState<EventItem[]>([]);
  const [endedEvents, setEndedEvents] = useState<EventItem[]>([]);
  const [hourIdx, setHourIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [forecastNote, setForecastNote] = useState('');
  const [zoneWind, setZoneWind] = useState<{ hours: number; kmh: number; from: number }[]>([]);
  const [protectedInfo, setProtectedInfo] = useState<ProtectedInfo | null>(null);
  const [route, setRoute] = useState<RouteInfo | null>(null);
  const [mapObj, setMapObj] = useState<MapLibreMap | null>(null);
  const [windSources, setWindSources] = useState<WindSource[]>([]);
  const [windGrid, setWindGrid] = useState<WindSource[]>([]);
  const [replayStep, setReplayStep] = useState(REPLAY_HOURS);
  const [replayPlaying, setReplayPlaying] = useState(false);
  const rawEvents = useRef<RawSet>({ active: [], ended: [] });
  const replayRef = useRef(0);
  const routeOk = useRef(false);
  const [simSpeed, setSimSpeed] = useState(SIM_SPEED.start);
  const [simTurn, setSimTurn] = useState(SIM_TURN.start);
  const [simResult, setSimResult] = useState<SimResult | null>(null);
  const [summarySpot, setSummarySpot] = useState<LngLat | null>(null);
  const [summaryPicking, setSummaryPicking] = useState(false);
  const [summaryEvent, setSummaryEvent] = useState<AiEvent | null>(null);
  const [aiToken, setAiToken] = useState(0);
  const [focusPoints, setFocusPoints] = useState<Focus[]>([]);
  const [testFires, setTestFires] = useState<TestFire[]>([]);
  const [placing, setPlacing] = useState(false);
  const [validation, setValidation] = useState<ValidationCase[] | null>(null);
  const [accuracySummary, setAccuracySummary] = useState<BenchmarkSummary | null>(null);
  const testRef = useRef<TestFire[]>([]);
  const minorRef = useRef(false);
  const reloadRef = useRef<(() => void) | null>(null);
  // Setz-Modus
  const placeOn = placing && !summaryPicking && testFires.length < MAX_TEST_FIRES;
  const placingRef = useRef(false);
  const replayAgo = on.replay ? REPLAY_HOURS - replayStep : 0;
  const simActive = on.sim && simResult?.state === 'ok';
  // Schalter mit Abhängigkeiten
  const set = (key: keyof Toggles, value: boolean) => {
    setOn((s) => ({ ...s, [key]: value }));
    if (key === 'escape' && !value) setRoute(null);
    if (key === 'forecast' && !value) {
      setPlaying(false);
      setOn((s) => ({ ...s, sim: false }));
      setSimResult(null);
    }
    if (key === 'sim') {
      if (value) setOn((s) => ({ ...s, forecast: true }));
      setSimResult(null);
    }
    if (key === 'replay' && !value) {
      setReplayPlaying(false);
      setReplayStep(REPLAY_HOURS);
    }
  };

  useEffect(() => {
    replayRef.current = replayAgo;
    routeOk.current = route?.state === 'ok';
  });
  const escapeRef = useRef(false);
  const summaryPickRef = useRef(false);
  const escapeToken = useRef(0);
  const [warnNote, setWarnNote] = useState('');

  // Karte aufbauen
  useEffect(() => {
    let off = false;
    let stop: (() => void) | undefined;
    loadMapStyle().then((style) => {
      if (off) return;
      const map = new MapLibreMap({
        container: ref.current!,
        style,
        center: [-8.0, 39.6],
        zoom: 6,
        maxZoom: 14,
        renderWorldCopies: false,
        dragRotate: true,
        maxPitch: 0,
        pitchWithRotate: false,
        attributionControl: false,
      });
      mapRef.current = map;
      addCollapsedAttribution(map);
      let timer: ReturnType<typeof setInterval>;
      let alive = true;
      let stopPulse = () => {};
      let stopFlow = () => {};
      limitCamera(map);
      const reveal = () => { if (alive) setRevealed(true); };
      // Einblenden
      const revealTimer = setTimeout(reveal, 1000);

      map.on('load', () => {
        if (window.matchMedia('(max-width: 720px)').matches) setOpen(false);
        // Auf Abdeckung warten
        const waiting = new Set(['mask', 'coast']);
        const onData = (e: { sourceId?: string }) => {
          if (!e.sourceId || !waiting.has(e.sourceId) || !map.isSourceLoaded(e.sourceId)) return;
          waiting.delete(e.sourceId);
          if (waiting.size === 0) {
            map.off('sourcedata', onData);
            map.once('idle', reveal);
            setTimeout(reveal, 250);
          }
        };
        map.on('sourcedata', onData);
        addMask(map);
        addOverlayLayers(map);
        // Ebenen anlegen
        for (const t of EVENT_TYPES) addEndedLayers(map, t);
        for (const t of EVENT_TYPES) addEventLayers(map, t);
        addPingLayers(map);
        setReady(true);
        setMapObj(map);
        stopPulse = startPulse(map);
        stopFlow = startRouteFlow(map, () => routeOk.current);

        let seq = 0;
        const load = async () => {
          const mine = ++seq;
          try {
            const [loaded, status] = await Promise.all([
              loadEvents(minorRef.current), fetch(`${API}/status`).then((r) => r.json()).catch(() => null)]);
            if (!alive || mine !== seq) return;
            setCounts(loaded.counts);
            setEvents(loaded.items);
            setEndedEvents(loaded.ended);
            rawEvents.current = loaded.raw;
            showEvents(map, loaded.raw, testRef.current, replayRef.current);
            setLastCheck(status?.last_ingest ?? null);
            setNow(Date.now());
            setReachable(true);
          } catch {
            if (alive) setReachable(false);
          }
        };
        reloadRef.current = load;
        load();
        timer = setInterval(load, 60_000);
      });

      const requestEscape = async (lng: number, lat: number, token: number) => {
        try {
          const tests = testRef.current;
          const res = tests.length
            ? await fetch(`${API}/escape/test`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ lat, lon: lng, points: testPoints(tests) }) })
            : await fetch(`${API}/escape?lat=${lat}&lon=${lng}`);
          if (!res.ok) throw new Error(String(res.status));
          const r = await res.json();
          if (!alive || token !== escapeToken.current) return;
          const feats: object[] = [pointFeature(lng, lat)];
          if (r.state === 'ok') {
            feats.push({ type: 'Feature', properties: {}, geometry: r.line });
            const end = r.line.coordinates[r.line.coordinates.length - 1];
            feats.push({ type: 'Feature', properties: { end: true }, geometry: { type: 'Point', coordinates: end } });
          }
          setSourceData(map, 'route', fc(feats));
          setRoute(r);
        } catch {
          if (alive && token === escapeToken.current) setRoute({ state: 'unavailable' });
        }
      };

      // Klick auf Karte
      const clusterLayers = EVENT_TYPES.flatMap((t) => [evId(t, 'cluster'), endedId(t, 'cluster')]);
      const pointLayers = EVENT_TYPES.flatMap((t) => [evId(t, 'point'), evId(t, 'raw'), endedId(t, 'point'), endedId(t, 'raw')]);
      map.on('click', async (e) => {
        // Test-Brand setzen
        if (placingRef.current) {
          const fire = { id: `test-${Date.now()}`, lon: e.lngLat.lng, lat: e.lngLat.lat, at: new Date().toISOString() };
          setTestFires((list) => (list.length >= MAX_TEST_FIRES ? list : [...list, fire]));
          setPlacing(false);
          return;
        }
        // Auswahl für Assistent
        if (summaryPickRef.current) {
          const clusters = featuresAt(map, e.point, clusterLayers);
          if (clusters.length) {
            await zoomIntoCluster(map, clusters[0]);
            return;
          }
          const [px, py] = [e.point.x, e.point.y];
          const near = map.queryRenderedFeatures([[px - PICK_RADIUS, py - PICK_RADIUS], [px + PICK_RADIUS, py + PICK_RADIUS]],
            { layers: pointLayers.filter((id) => map.getLayer(id)) });
          const hit = near[0];
          const hitProps = hit?.properties as EventProps | undefined;
          const [hx, hy] = hit ? (hit.geometry as unknown as { coordinates: number[] }).coordinates : [0, 0];
          const test = hit !== undefined && asObject(hitProps?.props).test === true;
          const spot = { lng: e.lngLat.lng, lat: e.lngLat.lat };
          const chosen: AiEvent | null = hit && hitProps?.id
            ? { id: hitProps.id, type: hitProps.type, label: test ? 'Test fire' : eventLabel(hitProps, hy, hx),
              lng: hx, lat: hy, ...(test ? { test: true } : {}) } : null;
          const done = () => {
            setSummaryEvent(chosen);
            setSummarySpot(chosen ? null : spot);
            setSummaryPicking(false);
          };
          if (e.originalEvent instanceof MouseEvent && e.originalEvent.buttons) {
            window.addEventListener('pointerup', done, { once: true });
          } else {
            done();
          }
          return;
        }
        // Gruppe aufzoomen
        const cluster = featuresAt(map, e.point, clusterLayers);
        if (cluster.length) {
          await zoomIntoCluster(map, cluster[0]);
          return;
        }
        // Orts-Fenster
        const place = featuresAt(map, e.point, ['places']);
        if (place.length) {
          const p = place[0].properties as Place;
          showPopup(map, e.lngLat, { accent: PLACE_COLOR[p.level] ?? PLACE_COLOR.unknown, title: p.name,
            sub: PLACE_LABEL[p.level] ?? p.level, lead: leaveText(p), note: 'Not an official warning.' });
          return;
        }
        // Fluchtroute
        if (escapeRef.current) {
          escapeToken.current += 1;
          setRoute({ state: 'loading' });
          requestEscape(e.lngLat.lng, e.lngLat.lat, escapeToken.current);
          return;
        }
        // Ereignis-Fenster
        const ev = featuresAt(map, e.point, pointLayers);
        if (ev.length) {
          showEventPopup(map, e.lngLat, ev[0].properties as EventProps, (item) => {
            setSummaryEvent(item);
            setSummarySpot(null);
            setSummaryPicking(false);
            setAiToken((n) => n + 1);
          });
          return;
        }
        // Schutzgebiet
        const area = featuresAt(map, e.point, ['protected-fill']);
        if (area.length) {
          const p = area[0].properties as { name: string; code: string };
          showPopup(map, e.lngLat, { accent: PROTECTED_COLOR, title: p.name, sub: 'Natura 2000 protected area',
            rows: [['Code', p.code]] });
        }
      });
      map.on('mousemove', (e) => {
        if (!summaryPickRef.current) return;
        const { x, y } = e.point;
        const hit = map.queryRenderedFeatures([[x - PICK_RADIUS, y - PICK_RADIUS], [x + PICK_RADIUS, y + PICK_RADIUS]],
          { layers: [...pointLayers, ...clusterLayers].filter((id) => map.getLayer(id)) });
        map.getCanvas().style.cursor = hit.length ? 'pointer' : 'crosshair';
      });
      for (const id of [...clusterLayers, 'places']) {
        map.on('mouseenter', id, () => { map.getCanvas().style.cursor = 'pointer'; });
        map.on('mouseleave', id, () => { map.getCanvas().style.cursor = ''; });
      }
      stop = () => { alive = false; clearTimeout(revealTimer); clearInterval(timer); stopPulse(); stopFlow(); mapRef.current = null; map.remove(); };
    });
    return () => { off = true; stop?.(); };
  }, []);

  // Kleine Ereignisse
  useEffect(() => {
    minorRef.current = on.minor;
    reloadRef.current?.();
  }, [on.minor]);

  // Ebenen ein/aus
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const t of EVENT_TYPES) {
      const show = on[t.key];
      setVisible(map, GROUPED_SUFFIXES.map((s) => evId(t, s)), show && on.group);
      setVisible(map, RAW_SUFFIXES.map((s) => evId(t, s)), show && !on.group);
      setVisible(map, ['cluster', 'count', 'point'].map((s) => endedId(t, s)), show && on.group);
      setVisible(map, [endedId(t, 'raw')], show && !on.group);
    }
  }, [ready, on]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    setVisible(map, ['zones-possible', 'zones-core', 'zones-core1', 'zones-core2', 'zone-outline', 'zone-labels'],
      on.forecast && !simActive);
    setVisible(map, ['sim-possible', 'sim-core', 'sim-old'], simActive);
    setVisible(map, ['places'], on.warn);
    setVisible(map, ['protected-fill', 'protected-line'], on.protectedAreas);
    setVisible(map, VALIDATION_LAYERS, on.validation);
  }, [ready, on, simActive]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const [id, band] of [['zones-possible', 'possible'], ['zones-core', 'core'], ['zones-core1', 'core1'],
      ['zones-core2', 'core2'], ['sim-possible', 'possible'], ['sim-core', 'core'], ['sim-old', 'possible']]) {
      map.setFilter(id, ['all', ['==', ['get', 'hours'], HOURS[hourIdx]], ['==', ['get', 'band'], band]]);
    }
  }, [ready, hourIdx]);

  // Prognose laden
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    let alive = true;
    const load = async () => {
      try {
        let zones;
        let alerts: { available: boolean; alerts: ProtectedAlert[] } | null = null;
        if (testFires.length) {
          const res = await fetch(`${API}/forecast/test`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ points: testFires.map((t) => ({ lat: t.lat, lon: t.lon })) }) });
          if (res.status === 422) {
            if (alive) setForecastNote('Test fires must be on land');
            return;
          }
          if (!res.ok) throw new Error(String(res.status));
          const j = await res.json();
          zones = j.zones;
          alerts = { available: true, alerts: j.alerts };
        } else {
          const [zonesRes, alertsRes] = await Promise.all([fetch(`${API}/forecast`), fetch(`${API}/protected-alerts`)]);
          if (!zonesRes.ok) throw new Error(String(zonesRes.status));
          zones = await zonesRes.json();
          if (alertsRes.ok) alerts = await alertsRes.json();
        }
        const shaped = withExtras(zones);
        setSourceData(map, 'zones', fc(shaped.zones.features));
        setSourceData(map, 'zone-outlines', fc(shaped.outlines.features));
        setWindSources(zones.features
          .filter((f: { properties: { band: string; hours: number; wind_kmh?: number } }) =>
            f.properties.band === 'possible' && f.properties.hours === 0 && f.properties.wind_kmh != null)
          .map((f: { geometry: Parameters<typeof centroid>[0]; properties: { wind_kmh: number; wind_from: number } }) => {
            const [lon, lat] = centroid(f.geometry);
            return { lon, lat, kmh: f.properties.wind_kmh, from: f.properties.wind_from };
          }));
        setZoneWind(zones.features
          .filter((f: { properties: { band: string; wind_kmh?: number } }) => f.properties.band === 'possible'
            && f.properties.wind_kmh != null)
          .map((f: { properties: { hours: number; wind_kmh: number; wind_from: number } }) => ({
            hours: f.properties.hours, kmh: f.properties.wind_kmh, from: f.properties.wind_from })));
        const n = new Set(zones.features.map((f: { properties: { cluster: string } }) => f.properties.cluster)).size;
        if (!alive) return;
        if (alerts) setProtectedInfo({ available: alerts.available, alerts: alerts.alerts });
        setForecastNote(n === 0 ? 'No active fires to forecast' : `${n} fire cluster${n > 1 ? 's' : ''}${testFires.length ? ' (with test fires)' : ''}`);
      } catch {
        if (alive) setForecastNote('Forecast not available');
      }
    };
    load();
    const t = setInterval(load, 60_000);
    return () => { alive = false; clearInterval(t); };
  }, [ready, testFires]);

  // Wind-Raster laden
  useEffect(() => {
    if (!on.wind) return;
    let alive = true;
    const load = () => fetch(`${API}/wind`).then((r) => r.json()).then((j) => {
      if (alive) setWindGrid(j.points ?? []);
    }).catch(() => {});
    load();
    const t = setInterval(load, 900_000);
    return () => { alive = false; clearInterval(t); };
  }, [on.wind]);

  useEffect(() => {
    testRef.current = testFires;
    const map = mapRef.current;
    if (map && ready) showEvents(map, rawEvents.current, testFires, replayAgo);
  }, [ready, replayAgo, testFires]);

  // Test-Brände setzen
  useEffect(() => {
    placingRef.current = placeOn;
    const map = mapRef.current;
    if (map && ready && !summaryPicking) map.getCanvas().style.cursor = placeOn ? 'crosshair' : '';
  }, [ready, placeOn, summaryPicking]);

  useEffect(() => {
    if (!replayPlaying) return;
    const t = setInterval(() => setReplayStep((s) => {
      if (s >= REPLAY_HOURS) {
        setReplayPlaying(false);
        return REPLAY_HOURS;
      }
      return Math.min(s + 1, REPLAY_HOURS);
    }), 90);
    return () => clearInterval(t);
  }, [replayPlaying]);

  useEffect(() => {
    if (!playing || !on.forecast) return;
    const t = setInterval(() => setHourIdx((i) => (i + 1) % HOURS.length), 1600);
    return () => clearInterval(t);
  }, [playing, on.forecast]);

  // Assistent-Ort
  useEffect(() => {
    summaryPickRef.current = summaryPicking;
    const map = mapRef.current;
    if (!map || !ready) return;
    map.getCanvas().style.cursor = summaryPicking ? 'crosshair' : '';
    const mark = summaryEvent ?? summarySpot;
    setSourceData(map, 'summary-spot', fc(mark ? [pointFeature(mark.lng, mark.lat)] : []));
  }, [ready, summarySpot, summaryEvent, summaryPicking]);

  // Fokus-Ping
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    setSourceData(map, 'focus-ping', fc(focusPoints.map((p) => pointFeature(p.lon, p.lat))));
    if (!focusPoints.length) return;
    const box = map.getContainer();
    const dock = document.querySelector('[data-ai-dock]');
    const covered = dock ? box.getBoundingClientRect().bottom - dock.getBoundingClientRect().top + 24 : 0;
    const lons = focusPoints.map((p) => p.lon);
    const lats = focusPoints.map((p) => p.lat);
    map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], {
      padding: { top: 70, left: Math.min(60, box.clientWidth * 0.1), bottom: Math.min(Math.max(covered, 40), box.clientHeight * 0.75),
        right: Math.min(390, box.clientWidth * 0.3) },
      maxZoom: 9.5, duration: 1200 });
    return startPing(map);
  }, [ready, focusPoints]);

  useEffect(() => {
    escapeRef.current = on.escape;
    escapeToken.current += 1;
    const map = mapRef.current;
    if (!on.escape && map && ready) setSourceData(map, 'route', fc([]));
  }, [ready, on.escape]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    setSourceData(map, 'sim-zones', fc(simResult?.after.zones.features ?? []));
    setSourceData(map, 'sim-old', fc(simResult?.before.zones.features ?? []));
  }, [ready, simResult]);

  // Simulation anfragen
  const fireCount = counts.fire ?? 0;
  useEffect(() => {
    if (!on.sim) return;
    const ctrl = new AbortController();
    const ask = async (quick: boolean) => {
      const res = await fetch(`${API}/simulate`, { method: 'POST', signal: ctrl.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ speed_factor: simSpeed, turn_deg: simTurn, quick,
          ...(testFires.length ? { points: testPoints(testFires) } : {}) }) });
      if (!res.ok) throw new Error(String(res.status));
      return res.json();
    };
    const timer = setTimeout(async () => {
      try {
        const fast = await ask(true);
        setSimResult(fast.state === 'ok' ? fast : null);
        if (fast.state !== 'ok') return;
        const full = await ask(false);
        if (full.state === 'ok') setSimResult(full);
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setSimResult(null);
      }
    }, 400);
    return () => { clearTimeout(timer); ctrl.abort(); };
  }, [on.sim, simSpeed, simTurn, fireCount, testFires]);

  const changeSim = (speed: number, turn: number) => {
    setSimSpeed(speed);
    setSimTurn(turn);
  };

  const simWarn = simActive ? simResult.after.warnings : null;
  // Orts-Warnungen laden
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    if (!on.warn) { setSourceData(map, 'places', fc([])); return; }
    let alive = true;
    let t: ReturnType<typeof setTimeout>;
    const show = (r: WarningsResult, prefix: string) => {
      if (r.state === 'computing') {
        setSourceData(map, 'places', fc([]));
        setWarnNote('Calculating warnings...');
      } else if (r.state === 'unavailable') {
        setSourceData(map, 'places', fc([]));
        setWarnNote('Warnings currently unavailable.');
      } else if (r.state === 'no_fire') {
        setWarnNote('No active fire, so no village is at risk.');
      } else {
        const list: Place[] = r.places;
        setSourceData(map, 'places', fc(list.map((p) => ({
          type: 'Feature', properties: p, geometry: { type: 'Point', coordinates: [p.lon, p.lat] } }))));
        const bad = list.filter((p) => p.level === 'red' || p.level === 'orange').length;
        setWarnNote(`${prefix}${bad} of ${list.length} nearby places may be cut off soon. Click a place for details.`);
      }
    };
    if (simWarn) {
      show(simWarn, 'Wind change: ');
      return;
    }
    const load = async () => {
      let next = 60_000;
      try {
        if (testFires.length) setWarnNote('Calculating warnings...');
        const res = testFires.length
          ? await fetch(`${API}/warnings/test`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ points: testPoints(testFires) }) })
          : await fetch(`${API}/warnings`);
        if (res.status === 422) {
          if (alive) setWarnNote('Test fires must be on land.');
          return;
        }
        if (!res.ok) throw new Error(String(res.status));
        const r = await res.json();
        if (!alive) return;
        if (r.state === 'computing') next = 10_000;
        show(r, '');
      } catch {
        if (alive) setWarnNote('Warnings not available.');
      }
      if (alive) t = setTimeout(load, next);
    };
    load();
    return () => { alive = false; clearTimeout(t); };
  }, [ready, on.warn, fireCount, simWarn, testFires]);

  // Prüfung laden
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    let alive = true;
    fetch(`${API}/validation`).then((r) => r.json()).then((r: Validation) => {
      if (!alive) return;
      const cases = r.available ? r.cases : [];
      const part = (geometry: unknown, id: string) => ({ type: 'Feature', properties: { id }, geometry });
      setValidation(cases);
      setAccuracySummary(r.summary ?? null);
      setSourceData(map, 'validation-real', fc(cases.map((c) => part(c.real, c.id))));
      setSourceData(map, 'validation-model', fc(cases.map((c) => part(c.modeled, c.id))));
      const bands = cases.flatMap((c) => [
        { type: 'Feature', properties: { id: c.id, band: 'possible', hours: 0 }, geometry: c.modeled },
        { type: 'Feature', properties: { id: c.id, band: 'core', hours: 0 }, geometry: c.modeled_likely }]);
      setSourceData(map, 'validation-zones', fc(withExtras({ type: 'FeatureCollection', features: bands } as never).zones.features));
      setSourceData(map, 'validation-start', fc(cases.map((c) => pointFeature(c.lon, c.lat))));
    }).catch(() => { if (alive) setValidation([]); });
    return () => { alive = false; };
  }, [ready]);

  // Schutzgebiete laden
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !on.protectedAreas) return;
    let alive = true;
    fetch(`${API}/protected`).then((r) => r.json()).then((r) => {
      if (alive) setSourceData(map, 'protected', r.geojson);
    }).catch(() => {});
    return () => { alive = false; };
  }, [ready, on.protectedAreas]);

  // Werte für die Anzeige
  const alerts = uniqueAlerts(protectedInfo?.available ? protectedInfo.alerts : []);
  const stale = lastCheck !== null && now - Date.parse(lastCheck) > STALE_MIN * 60_000;
  const windNow = zoneWind.find((z) => z.hours === HOURS[hourIdx]) ?? null;

  // Hinfliegen
  const flyToEvent = (g: EventGroup) => mapRef.current?.flyTo({ center: [g.lon, g.lat], zoom: 10.5 });
  const flyToPoint = (lon: number, lat: number) => mapRef.current?.flyTo({ center: [lon, lat], zoom: 10.5 });
  const clearRoute = () => {
    escapeToken.current += 1;
    setRoute(null);
    const map = mapRef.current;
    if (map && ready) setSourceData(map, 'route', fc([]));
  };

  return (
    <div style={{ position: 'relative', width: '100%', height: '100vh' }}>
      <div ref={ref} style={{ width: '100%', height: '100%', opacity: revealed ? 1 : 0, transition: 'opacity 0.4s' }} />
      <StatusBar counts={counts} reachable={reachable} lastCheck={lastCheck} stale={stale}
        alerts={alerts} />
      <WindFlow map={revealed ? mapObj : null} fireSources={windSources} area={on.wind ? windGrid : null} />
      <MapCards route={route} onClearRoute={clearRoute} placing={placeOn} testCount={testFires.length}
        onDonePlacing={() => setPlacing(false)} />
      <SummaryPanel validation={validation} summary={accuracySummary} onAccuracy={() => set('validation', true)} spot={summarySpot} event={summaryEvent} openToken={aiToken} testFires={testFires} picking={summaryPicking}
        onFocus={setFocusPoints} onPick={() => { setPlacing(false); setSummaryPicking(!summaryPicking); }}
        onClearSpot={() => { setSummarySpot(null); setSummaryPicking(false); }}
        onClearEvent={() => { setSummaryEvent(null); setSummaryPicking(false); }} />
      <LayerPanel validation={validation} summary={accuracySummary} on={on} set={set} counts={counts} hourIdx={hourIdx} setHourIdx={setHourIdx}
        sim={{ speed: simSpeed, turn: simTurn }} setSim={changeSim}
        forecastNote={forecastNote} wind={windNow && { kmh: windNow.kmh, from: windNow.from }}
        playing={playing} setPlaying={setPlaying}
        replayStep={replayStep} setReplayStep={setReplayStep} replayPlaying={replayPlaying}
        setReplayPlaying={setReplayPlaying} replayText={replayLabel(replayAgo, now)} groups={groupEvents(events)} endedGroups={groupEvents(endedEvents)} onPickEvent={flyToEvent}
        testFires={testFires} placing={placeOn} setPlacing={(p) => { setPlacing(p); if (p) setSummaryPicking(false); }}
        onFlyTo={flyToPoint} onRemoveTest={(id) => setTestFires((l) => l.filter((x) => x.id !== id))}
        onClearTests={() => setTestFires([])}
        protectedInfo={protectedInfo} warnNote={warnNote} lastCheck={lastCheck} now={now}
        open={open} setOpen={setOpen} />
    </div>
  );
}
