// Live-Karte von Portugal mit Ereignissen, Prognose, Schutzgebieten, Fluchtrouten, Orts-Warnungen, Simulation und Lagebericht.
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
  API, DEFAULT_ON, EVENT_TYPES, HOURS, LAND, PLACE_COLOR, PLACE_LABEL, PROTECTED_COLOR, REPLAY_HOURS, ROUTE_COLOR,
  SIM_SPEED, SIM_TURN, STALE_MIN, alertText, stormInfo, fc, fullTime, groupEvents, leaveText, replayLabel, timeAgo,
  uniqueAlerts,
  type EventGroup, type EventItem, type EventLayerType, type Place, type ProtectedInfo, type RouteInfo, type SimResult,
  type Toggles, type WarningsResult, type WindSource,
} from './mapConfig';
import type { ProtectedAlert } from '../lib/hazardModel';

// Nötig für Next.js: Worker-Datei explizit angeben
setWorkerUrl(new URL('maplibre-gl/dist/maplibre-gl-worker.mjs', import.meta.url).href);

type LngLat = { lng: number; lat: number };
type FocusPoint = { lat: number; lon: number };
type EventProps = { type: string; severity: number; ts: string; valid_until: string; source: string;
  props: unknown; near: unknown; ended_ts?: string };

const GROUPED_SUFFIXES = ['cluster', 'count', 'point', 'glow', 'pulse'];
const RAW_SUFFIXES = ['raw', 'rawglow', 'rawpulse'];
const FRESH = ['<', ['coalesce', ['get', 'life'], 1], 0.5];
const IS_LINE = ['==', ['geometry-type'], 'LineString'];
const IS_POINT = ['==', ['geometry-type'], 'Point'];
const IS_END = ['has', 'end'];
const HIDDEN = { visibility: 'none' } as const;

type FireFeature = { properties: { ageH: number } };

const evId = (t: EventLayerType, suffix: string) => `ev-${t.id}-${suffix}`;
const visibility = (show: boolean) => (show ? 'visible' : 'none');

function setSourceData(map: MapLibreMap, id: string, data: Parameters<GeoJSONSource['setData']>[0]) {
  (map.getSource(id) as GeoJSONSource).setData(data);
}

function setVisible(map: MapLibreMap, ids: string[], show: boolean) {
  for (const id of ids) map.setLayoutProperty(id, 'visibility', visibility(show));
}

function featuresAt(map: MapLibreMap, point: PointLike, ids: string[]): MapGeoJSONFeature[] {
  return map.queryRenderedFeatures(point, { layers: ids.filter((id) => map.getLayer(id)) });
}

function alertSummary(alerts: ProtectedAlert[]): string {
  if (alerts.length === 0) return '';
  const first = alertText(alerts[0]);
  return alerts.length > 1 ? `${first} · ${alerts.length - 1} more` : first;
}

// Info-Fenster aus reinem Text, weil Namen aus externen Quellen stammen
function showPopup(map: MapLibreMap, lngLat: LngLat, title: string, lines: string[]) {
  const box = document.createElement('div');
  const head = document.createElement('strong');
  head.textContent = title;
  box.append(head);
  for (const line of lines) {
    const row = document.createElement('div');
    row.textContent = line;
    box.append(row);
  }
  new Popup({ maxWidth: '260px' }).setLngLat(lngLat).setDOMContent(box).addTo(map);
}

// Die Quellenangabe der Karte ist standardmäßig zugeklappt (nur der kleine i-Knopf)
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

// Eigenschaften verschachtelter Werte kommen von der Karte als Text zurück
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

function showEventPopup(map: MapLibreMap, lngLat: LngLat, p: EventProps) {
  const t = EVENT_TYPES.find((x) => x.id === p.type);
  const extra = asObject(p.props);
  const near = asObject(p.near);
  const named = [extra.place, extra.name].find((x) => typeof x === 'string') as string | undefined;
  const storm = p.type === 'storm' || p.type === 'flood' ? stormInfo(extra, lngLat.lat, lngLat.lng) : null;
  const where = storm ? storm.where : typeof near.name === 'string' ? `Near ${near.name}` : (named ?? '');

  const box = document.createElement('div');
  box.className = 'cm-pop';
  const endedAt = typeof p.ended_ts === 'string' ? p.ended_ts : null;
  const sub = [where, endedAt ? 'ended' : ''].filter(Boolean).join(' · ');
  box.append(textEl('strong', storm ? storm.kind : (t?.short ?? p.type), 'cm-pop-title'));
  if (sub) box.append(textEl('div', sub, 'cm-pop-type'));
  const big = textEl('div', storm ? storm.strength : Number(p.severity).toFixed(1), 'cm-pop-big');
  if (!storm) big.append(textEl('span', STRENGTH_LABEL[p.type] ?? 'strength'));
  if (endedAt) {
    box.append(big, textEl('div', `Ended ${timeAgo(endedAt)}`, 'cm-pop-small'),
      textEl('div', `Started: ${fullTime(p.ts)}`), textEl('div', `Ended: ${fullTime(endedAt)}`));
  } else {
    box.append(big, textEl('div', `Detected ${timeAgo(p.ts)}`, 'cm-pop-small'),
      textEl('div', `Time: ${fullTime(p.ts)}`));
  }
  if (typeof near.km === 'number') box.append(textEl('div', `Distance to ${near.name}: ${near.km} km`));
  box.append(textEl('div', `Source: ${p.source}`, 'cm-pop-small'));
  new Popup({ maxWidth: '280px' }).setLngLat(lngLat).setDOMContent(box).addTo(map);
}

async function zoomIntoCluster(map: MapLibreMap, f: MapGeoJSONFeature) {
  const src = map.getSource(f.source) as GeoJSONSource;
  const zoom = await src.getClusterExpansionZoom(f.properties.cluster_id);
  map.easeTo({ center: (f.geometry as unknown as { coordinates: [number, number] }).coordinates,
    zoom: Math.min(zoom + 0.5, 12) });
}

// Die Kartenmitte bleibt in Portugal, und man kann nur so weit herauszoomen, dass Portugal das Fenster noch füllt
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

// Alles außer Portugal wird in etwas dunklerem Wasserblau überdeckt, unter den Beschriftungen, die nur für Orte in Portugal gelten
function addMask(map: MapLibreMap) {
  const layers = map.getStyle().layers;
  const firstSymbol = layers.findIndex((l) => l.type === 'symbol');
  const firstId = layers[firstSymbol].id;
  map.addSource('mask', { type: 'geojson', data: '/portugal-mask.geojson' });
  map.addLayer({ id: 'mask', type: 'fill', source: 'mask', paint: {
    'fill-color': OUTSIDE_WATER, 'fill-opacity': 1 } }, firstId);
  // Brücken und Gebäude gehören unter die Abdeckung, nur die Grenzlinien bleiben darüber
  for (const l of layers.slice(firstSymbol)) {
    if (l.type !== 'symbol' && !/^boundary/.test(l.id)) map.moveLayer(l.id, 'mask');
  }
  // Küstenlinie von Portugal (dunkel) und blasse Küsten der Nachbarländer, über der Abdeckung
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

// Schräge Streifen für Schutzgebiete, damit sie sich vom einfarbigen Wald abheben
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

// Kleiner weißer Pfeil, der entlang der Route in Fahrtrichtung zeigt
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

function addOverlayLayers(map: MapLibreMap) {
  addHatchImage(map);
  addArrowImage(map);
  map.addSource('protected', { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'protected-fill', type: 'fill', source: 'protected', layout: HIDDEN,
    paint: { 'fill-pattern': 'protected-hatch' } });
  map.addLayer({ id: 'protected-line', type: 'line', source: 'protected', layout: HIDDEN,
    paint: { 'line-color': PROTECTED_COLOR, 'line-width': 1.5, 'line-opacity': 0.9 } });

  // Prognose: helle mögliche Zone unten, darüber der Kern mit weichem Verlauf nach innen, dazu Umrisse je Zeitpunkt
  map.addSource('zones', { type: 'geojson', data: fc([]) });
  map.addSource('zone-outlines', { type: 'geojson', data: fc([]) });
  for (const [id, color, opacity] of [['zones-possible', '#fa5252', 0.16], ['zones-core', '#e03131', 0.24],
    ['zones-core1', '#e03131', 0.12], ['zones-core2', '#c92a2a', 0.14]] as const) {
    map.addLayer({ id, type: 'fill', source: 'zones', layout: HIDDEN,
      paint: { 'fill-color': color, 'fill-opacity': opacity } });
  }
  map.addLayer({ id: 'zone-outline', type: 'line', source: 'zone-outlines', layout: HIDDEN,
    paint: { 'line-color': '#d6336c', 'line-width': 1.4, 'line-opacity': 0.85, 'line-dasharray': [3, 2] } });
  map.addLayer({ id: 'zone-labels', type: 'symbol', source: 'zone-outlines',
    layout: { ...HIDDEN, 'symbol-placement': 'line', 'symbol-spacing': 420, 'text-field': ['get', 'label'],
      'text-font': ['Noto Sans Bold'], 'text-size': 11.5, 'text-letter-spacing': 0.04 } as never,
    paint: { 'text-color': '#b02a52', 'text-halo-color': '#ffffff', 'text-halo-width': 2 } });

  // Simulation: neue Zonen gefüllt, die bisherige Prognose nur als gestrichelter Umriss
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
    paint: { 'circle-radius': 7, 'circle-color': '#1c7ed6', 'circle-stroke-color': '#fff',
      'circle-stroke-width': 2 } });
  map.addLayer({ id: 'route-end', type: 'circle', source: 'route', filter: ['all', IS_POINT, IS_END] as never,
    paint: { 'circle-radius': 7, 'circle-color': ROUTE_COLOR, 'circle-stroke-color': '#fff',
      'circle-stroke-width': 2 } });

  map.addSource('summary-spot', { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'summary-spot', type: 'circle', source: 'summary-spot', paint: {
    'circle-radius': 8, 'circle-color': '#1c7ed6', 'circle-opacity': 0.25, 'circle-stroke-color': '#1c7ed6',
    'circle-stroke-width': 3 } });

  map.addSource('places', { type: 'geojson', data: fc([]) });
  map.addLayer({ id: 'places', type: 'circle', source: 'places', layout: HIDDEN,
    paint: { 'circle-radius': 6, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5,
      'circle-color': ['match', ['get', 'level'], 'red', PLACE_COLOR.red,
        'orange', PLACE_COLOR.orange, 'green', PLACE_COLOR.green, PLACE_COLOR.unknown] } });
}

// Eine Ereignis-Art zweimal: gruppiert (Quelle grp) und einzeln (Quelle raw)
function addEventLayers(map: MapLibreMap, t: EventLayerType) {
  const grp = evId(t, 'grp');
  const raw = evId(t, 'raw');
  map.addSource(grp, { type: 'geojson', data: fc([]), cluster: true, clusterRadius: 45, clusterMaxZoom: 9 });
  map.addSource(raw, { type: 'geojson', data: fc([]) });

  const radius = ['interpolate', ['linear'], ['get', 'severity'], 0, 4, 10, 12];
  // Je älter das Ereignis im Verhältnis zu seiner Haltbarkeit, desto blasser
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

// Beendete Ereignisse: gleiche Farbe wie die Art, nur als blasser Ring ohne Füllung, gruppiert oder einzeln wie die aktiven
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
      'circle-radius': 10, 'circle-color': '#1c7ed6', 'circle-opacity': 0, 'circle-stroke-color': '#1c7ed6',
      'circle-stroke-width': 3, 'circle-stroke-opacity': 0, 'circle-pitch-alignment': 'map' } });
  }
}

// Zwei Ringe wachsen nacheinander um die genannten Orte und verblassen, nach einigen Sekunden ist Schluss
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

// Sanft pulsierende Ringe um frische Ereignisse (aus bei "reduzierte Bewegung"), liefert die Stopp-Funktion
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

// Die Striche auf der Route laufen in Fahrtrichtung, solange es eine Route gibt (aus bei "reduzierte Bewegung")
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

// Brände zeigen, beim Zeitregler nur die bis dahin erkannten
function showFires(map: MapLibreMap, feats: FireFeature[], hoursAgo: number) {
  const t = EVENT_TYPES[0];
  const shown = hoursAgo > 0 ? feats.filter((f) => f.properties.ageH >= hoursAgo) : feats;
  setSourceData(map, evId(t, 'grp'), fc(shown));
  setSourceData(map, evId(t, 'raw'), fc(shown));
}

// Ereignisse laden, Alter (life, 0 bis 1) ergänzen, Anzahl je Art und die Liste für das Panel zurückgeben
async function loadEvents(map: MapLibreMap, replayAgo: number):
  Promise<{ counts: Record<string, number>; items: EventItem[]; fires: FireFeature[]; ended: EventItem[] }> {
  const res = await fetch(`${API}/events`);
  if (!res.ok) throw new Error(String(res.status));
  const data = await res.json();
  const ended = await loadEnded(map);
  const counts: Record<string, number> = {};
  const items: EventItem[] = [];
  let fires: FireFeature[] = [];
  const nowMs = Date.now();
  for (const t of EVENT_TYPES) {
    const feats = data.features.filter((f: { properties: { type: string } }) => f.properties.type === t.id);
    counts[t.id] = feats.length;
    for (const f of feats) {
      const a = Date.parse(f.properties.ts), b = Date.parse(f.properties.valid_until);
      f.properties.life = b > a ? Math.min(Math.max((nowMs - a) / (b - a), 0), 1) : 0;
      f.properties.ageH = (nowMs - a) / 3_600_000;
      const p = f.properties;
      const storm = t.id === 'storm' || t.id === 'flood' ? stormInfo(p.props ?? {}, f.geometry.coordinates[1], f.geometry.coordinates[0]) : null;
      items.push({ id: p.id, type: p.type, lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1],
        severity: Number(p.severity), ts: p.ts, valid_until: p.valid_until, near: p.near ?? null,
        place: storm ? storm.title : [p.props?.place, p.props?.name].find((x) => typeof x === 'string') ?? '',
        detail: storm?.strength });
    }
    if (t === EVENT_TYPES[0]) {
      fires = feats;
      showFires(map, feats, replayAgo);
      continue;
    }
    setSourceData(map, evId(t, 'grp'), fc(feats));
    setSourceData(map, evId(t, 'raw'), fc(feats));
  }
  return { counts, items, fires, ended };
}

// Beendete Ereignisse der letzten 48 Stunden: als blasse Ringe zeichnen, ein Ausfall ist nicht schlimm
async function loadEnded(map: MapLibreMap): Promise<EventItem[]> {
  let feats: { geometry: { coordinates: number[] }; properties: Record<string, never> }[] = [];
  try {
    const res = await fetch(`${API}/events/ended`);
    if (res.ok) feats = (await res.json()).features;
  } catch {
    feats = [];
  }
  for (const t of EVENT_TYPES) {
    const mine = feats.filter((f) => (f.properties as Record<string, unknown>).type === t.id);
    setSourceData(map, endedId(t, 'grp'), fc(mine as never));
    setSourceData(map, endedId(t, 'raw'), fc(mine as never));
  }
  return feats.map((f) => {
    const p = f.properties as Record<string, unknown>;
    const lon = f.geometry.coordinates[0], lat = f.geometry.coordinates[1];
    const info = p.type === 'storm' || p.type === 'flood' ? stormInfo((p.props ?? {}) as Record<string, unknown>, lat, lon) : null;
    return { id: String(p.id), type: String(p.type), lon, lat, severity: Number(p.severity), ts: String(p.ts),
      valid_until: String(p.valid_until), near: (p.near ?? null) as EventItem['near'], ended: String(p.ended_ts),
      place: info ? info.title : [(p.props as Record<string, unknown>)?.place, (p.props as Record<string, unknown>)?.name]
        .find((x) => typeof x === 'string') as string ?? '', detail: info?.strength };
  });
}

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
  const [emptyDismissed, setEmptyDismissed] = useState(false);
  const [mapObj, setMapObj] = useState<MapLibreMap | null>(null);
  const [windSources, setWindSources] = useState<WindSource[]>([]);
  const [windGrid, setWindGrid] = useState<WindSource[]>([]);
  const [replayStep, setReplayStep] = useState(REPLAY_HOURS);
  const [replayPlaying, setReplayPlaying] = useState(false);
  const fireFeats = useRef<FireFeature[]>([]);
  const replayRef = useRef(0);
  const routeOk = useRef(false);
  const [simSpeed, setSimSpeed] = useState(SIM_SPEED.start);
  const [simTurn, setSimTurn] = useState(SIM_TURN.start);
  const [simResult, setSimResult] = useState<SimResult | null>(null);
  const [summarySpot, setSummarySpot] = useState<LngLat | null>(null);
  const [summaryPicking, setSummaryPicking] = useState(false);
  const [focusPoints, setFocusPoints] = useState<FocusPoint[]>([]);
  const replayAgo = on.replay ? REPLAY_HOURS - replayStep : 0;
  const simActive = on.sim && simResult?.state === 'ok';
  const set =(key: keyof Toggles, value: boolean) => {
    setOn((s) => ({ ...s, [key]: value }));
    if (key === 'escape' && !value) setRoute(null);
    if (key === 'forecast' && !value) {
      setPlaying(false);
      setOn((s) => ({ ...s, sim: false }));
      setSimResult(null);
    }
    if (key === 'sim') {
      // Die Simulation braucht den Zeit-Regler der Prognose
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
      // Spätestens eine Sekunde nach dem Start wird die Karte sichtbar
      const revealTimer = setTimeout(() => { if (alive) setRevealed(true); }, 1000);

      map.on('load', () => {
        // Auf kleinen Bildschirmen startet das Panel eingeklappt
        if (window.matchMedia('(max-width: 720px)').matches) setOpen(false);
        // Die Karte bleibt unsichtbar, bis die Abdeckung geladen ist, sonst sieht man kurz Spanien
        const reveal = () => { if (alive) setRevealed(true); };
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
        // Live-Ereignisse zuletzt, damit sie ganz oben liegen
        for (const t of EVENT_TYPES) addEndedLayers(map, t);
        for (const t of EVENT_TYPES) addEventLayers(map, t);
        addPingLayers(map);
        setReady(true);
        setMapObj(map);
        stopPulse = startPulse(map);
        stopFlow = startRouteFlow(map, () => routeOk.current);

        const load = async () => {
          try {
            const [loaded, status] = await Promise.all([
              loadEvents(map, replayRef.current), fetch(`${API}/status`).then((r) => r.json()).catch(() => null)]);
            if (!alive) return;
            setCounts(loaded.counts);
            setEvents(loaded.items);
            setEndedEvents(loaded.ended);
            fireFeats.current = loaded.fires;
            setLastCheck(status?.last_ingest ?? null);
            setNow(Date.now());
            setReachable(true);
          } catch {
            if (alive) setReachable(false);
          }
        };
        load();
        timer = setInterval(load, 60_000);
      });

      const requestEscape = async (lng: number, lat: number, token: number) => {
        try {
          const res = await fetch(`${API}/escape?lat=${lat}&lon=${lng}`);
          if (!res.ok) throw new Error(String(res.status));
          const r = await res.json();
          if (!alive || token !== escapeToken.current) return;
          const feats: object[] = [{ type: 'Feature', properties: {},
            geometry: { type: 'Point', coordinates: [lng, lat] } }];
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

      // Reihenfolge beim Klick: Gruppe, Ort, Fluchtroute, Ereignis, Schutzgebiet
      const clusterLayers = EVENT_TYPES.flatMap((t) => [evId(t, 'cluster'), endedId(t, 'cluster')]);
      const pointLayers = EVENT_TYPES.flatMap((t) => [evId(t, 'point'), evId(t, 'raw'), endedId(t, 'point'), endedId(t, 'raw')]);
      map.on('click', async (e) => {
        if (summaryPickRef.current) {
          const spot = { lng: e.lngLat.lng, lat: e.lngLat.lat };
          const done = () => { setSummarySpot(spot); setSummaryPicking(false); };
          if (e.originalEvent instanceof MouseEvent && e.originalEvent.buttons) {
            window.addEventListener('pointerup', done, { once: true });
          } else {
            done();
          }
          return;
        }
        const cluster = featuresAt(map, e.point, clusterLayers);
        if (cluster.length) {
          await zoomIntoCluster(map, cluster[0]);
          return;
        }
        const place = featuresAt(map, e.point, ['places']);
        if (place.length) {
          const p = place[0].properties as Place;
          showPopup(map, e.lngLat, p.name, [
            PLACE_LABEL[p.level] ?? p.level, leaveText(p), 'Not an official warning']);
          return;
        }
        if (escapeRef.current) {
          escapeToken.current += 1;
          setRoute({ state: 'loading' });
          requestEscape(e.lngLat.lng, e.lngLat.lat, escapeToken.current);
          return;
        }
        const ev = featuresAt(map, e.point, pointLayers);
        if (ev.length) {
          showEventPopup(map, e.lngLat, ev[0].properties as EventProps);
          return;
        }
        const area = featuresAt(map, e.point, ['protected-fill']);
        if (area.length) {
          const p = area[0].properties as { name: string; code: string };
          showPopup(map, e.lngLat, p.name, [`Code: ${p.code}`, 'Natura 2000 protected area']);
        }
      });
      for (const id of [...clusterLayers, 'places']) {
        map.on('mouseenter', id, () => { map.getCanvas().style.cursor = 'pointer'; });
        map.on('mouseleave', id, () => { map.getCanvas().style.cursor = ''; });
      }
      stop = () => { alive = false; clearTimeout(revealTimer); clearInterval(timer); stopPulse(); stopFlow(); mapRef.current = null; map.remove(); };
    });
    return () => { off = true; stop?.(); };
  }, []);

  // Ereignisse ein- und ausblenden, gruppiert oder einzeln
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
  }, [ready, on, simActive]);

  // Zeitpunkt der Prognose
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const [id, band] of [['zones-possible', 'possible'], ['zones-core', 'core'], ['zones-core1', 'core1'],
      ['zones-core2', 'core2'], ['sim-possible', 'possible'], ['sim-core', 'core'], ['sim-old', 'possible']]) {
      map.setFilter(id, ['all', ['==', ['get', 'hours'], HOURS[hourIdx]], ['==', ['get', 'band'], band]]);
    }
  }, [ready, hourIdx]);

  // Prognose und automatische Schutzgebiets-Warnung, immer aktiv
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    let alive = true;
    const load = async () => {
      try {
        const [zonesRes, alertsRes] = await Promise.all([
          fetch(`${API}/forecast`), fetch(`${API}/protected-alerts`)]);
        if (!zonesRes.ok) throw new Error(String(zonesRes.status));
        const zones = await zonesRes.json();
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
        if (alertsRes.ok) {
          const a = await alertsRes.json();
          if (alive) setProtectedInfo({ available: a.available, alerts: a.alerts });
        }
        setForecastNote(n === 0 ? 'No active fires to forecast' : `${n} fire cluster${n > 1 ? 's' : ''}`);
      } catch {
        if (alive) setForecastNote('Forecast not available');
      }
    };
    load();
    const t = setInterval(load, 60_000);
    return () => { alive = false; clearInterval(t); };
  }, [ready]);

  // Wind über ganz Portugal, nur solange "Wind flow in all areas" an ist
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

  // Zeitregler: nur die bis dahin erkannten Brände zeigen, Abspielen läuft von früher bis jetzt
  useEffect(() => {
    const map = mapRef.current;
    if (map && ready) showFires(map, fireFeats.current, replayAgo);
  }, [ready, replayAgo]);

  useEffect(() => {
    if (!replayPlaying) return;
    const t = setInterval(() => setReplayStep((s) => {
      if (s >= REPLAY_HOURS) {
        setReplayPlaying(false);
        return REPLAY_HOURS;
      }
      return Math.min(s + 0.4, REPLAY_HOURS);
    }), 90);
    return () => clearInterval(t);
  }, [replayPlaying]);

  // Abspielen der Prognose: alle paar Sekunden zum nächsten Zeitpunkt
  useEffect(() => {
    if (!playing || !on.forecast) return;
    const t = setInterval(() => setHourIdx((i) => (i + 1) % HOURS.length), 1600);
    return () => clearInterval(t);
  }, [playing, on.forecast]);

  // Gewählter Ort für den Assistenten: Markierung und Fadenkreuz beim Auswählen
  useEffect(() => {
    summaryPickRef.current = summaryPicking;
    const map = mapRef.current;
    if (!map || !ready) return;
    map.getCanvas().style.cursor = summaryPicking ? 'crosshair' : '';
    setSourceData(map, 'summary-spot', fc(summarySpot ? [{ type: 'Feature', properties: {},
      geometry: { type: 'Point', coordinates: [summarySpot.lng, summarySpot.lat] } }] : []));
  }, [ready, summarySpot, summaryPicking]);

  // Vom Assistenten genannte Orte: Karte fährt dorthin und die Orte pingen
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    setSourceData(map, 'focus-ping', fc(focusPoints.map((p) => ({ type: 'Feature', properties: {},
      geometry: { type: 'Point', coordinates: [p.lon, p.lat] } }))));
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

  // Fluchtroute: Klick-Modus und Aufräumen
  useEffect(() => {
    escapeRef.current = on.escape;
    escapeToken.current += 1;
    const map = mapRef.current;
    if (!on.escape && map && ready) setSourceData(map, 'route', fc([]));
  }, [ready, on.escape]);

  // Neue Zonen und alter Umriss der Simulation
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    setSourceData(map, 'sim-zones', fc(simResult?.after.zones.features ?? []));
    setSourceData(map, 'sim-old', fc(simResult?.before.zones.features ?? []));
  }, [ready, simResult]);

  // Simulation anfragen, erst 400 ms nachdem sich ein Regler zuletzt bewegt hat, ältere Anfragen werden abgebrochen.
  // Erst kommen die Zonen sofort (quick), danach Orte und Bericht.
  const fireCount = counts.fire ?? 0;
  useEffect(() => {
    if (!on.sim) return;
    const ctrl = new AbortController();
    const ask = async (quick: boolean) => {
      const res = await fetch(`${API}/simulate`, { method: 'POST', signal: ctrl.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ speed_factor: simSpeed, turn_deg: simTurn, quick }) });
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
  }, [on.sim, simSpeed, simTurn, fireCount]);

  const changeSim = (speed: number, turn: number) => {
    setSimSpeed(speed);
    setSimTurn(turn);
  };

  // Orts-Warnungen laden, solange sie eingeschaltet sind, und neu, wenn sich die Brände ändern.
  // Läuft eine Simulation, zeigt die Karte deren Orte.
  const simWarn = simActive ? simResult.after.warnings : null;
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
        const res = await fetch(`${API}/warnings`);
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
  }, [ready, on.warn, fireCount, simWarn]);

  // Schutzgebiete laden, sobald die Ebene an ist
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !on.protectedAreas) return;
    let alive = true;
    fetch(`${API}/protected`).then((r) => r.json()).then((r) => {
      if (alive) setSourceData(map, 'protected', r.geojson);
    }).catch(() => {});
    return () => { alive = false; };
  }, [ready, on.protectedAreas]);

  // Warnung: eine mögliche Feuerzone kann ein Schutzgebiet erreichen
  const alerts = uniqueAlerts(protectedInfo?.available ? protectedInfo.alerts : []);
  const stale = lastCheck !== null && now - Date.parse(lastCheck) > STALE_MIN * 60_000;
  const windNow = zoneWind.find((z) => z.hours === HOURS[hourIdx]) ?? null;

  const flyToEvent = (g: EventGroup) => mapRef.current?.flyTo({ center: [g.lon, g.lat], zoom: 10.5 });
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
        alert={alertSummary(alerts)} />
      <WindFlow map={revealed ? mapObj : null} fireSources={windSources} area={on.wind ? windGrid : null} />
      <MapCards noFires={reachable === true && (counts.fire ?? 0) === 0 && !emptyDismissed}
        lastCheck={lastCheck} stale={stale} onDismissEmpty={() => setEmptyDismissed(true)}
        route={route} onClearRoute={clearRoute} />
      <SummaryPanel spot={summarySpot} picking={summaryPicking} onFocus={setFocusPoints}
        onPick={() => setSummaryPicking(!summaryPicking)} onClearSpot={() => { setSummarySpot(null); setSummaryPicking(false); }} />
      <LayerPanel on={on} set={set} counts={counts} hourIdx={hourIdx} setHourIdx={setHourIdx}
        sim={{ speed: simSpeed, turn: simTurn }} setSim={changeSim}
        forecastNote={forecastNote} wind={windNow && { kmh: windNow.kmh, from: windNow.from }}
        playing={playing} setPlaying={setPlaying}
        replayStep={replayStep} setReplayStep={setReplayStep} replayPlaying={replayPlaying}
        setReplayPlaying={setReplayPlaying} replayText={replayLabel(replayAgo, now)} groups={groupEvents(events)} endedGroups={groupEvents(endedEvents)} onPickEvent={flyToEvent}
        protectedInfo={protectedInfo} warnNote={warnNote} lastCheck={lastCheck} now={now}
        open={open} setOpen={setOpen} />
    </div>
  );
}
