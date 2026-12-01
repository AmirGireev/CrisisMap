// Live-Karte von Portugal mit Ereignissen, Prognose, Schutzgebieten, Fluchtrouten und Orts-Warnungen.
'use client';
import { useEffect, useRef, useState } from 'react';
import { Map as MapLibreMap, Popup, setWorkerUrl, type GeoJSONSource } from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import LayerPanel from './LayerPanel';
import StatusBar from './StatusBar';
import { loadMapStyle } from './mapTheme';
import {
  API, AREA, DEFAULT_ON, EVENT_TYPES, HOURS, LAND, PLACE_COLOR, PLACE_LABEL, PROTECTED_COLOR,
  alertText, describeEscape, fc, leaveText, uniqueAlerts, type Place, type ProtectedInfo, type Toggles,
} from './mapConfig';

// Nötig für Next.js: Worker-Datei explizit angeben
setWorkerUrl(new URL('maplibre-gl/dist/maplibre-gl-worker.mjs', import.meta.url).href);

// Info-Fenster aus reinem Text, weil Namen aus externen Quellen stammen
function showPopup(map: MapLibreMap, lngLat: { lng: number; lat: number }, title: string,
  lines: string[]) {
  const box = document.createElement('div');
  const head = document.createElement('strong');
  head.textContent = title;
  box.append(head);
  for (const l of lines) {
    const d = document.createElement('div');
    d.textContent = l;
    box.append(d);
  }
  new Popup({ maxWidth: '260px' }).setLngLat(lngLat).setDOMContent(box).addTo(map);
}

const LAYER_SUFFIX = ['cluster', 'count', 'point', 'glow', 'pulse'];
const RAW_SUFFIX = ['raw', 'rawglow', 'rawpulse'];
const FRESH = ['<', ['coalesce', ['get', 'life'], 1], 0.5];

const fmtTime = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso
    : `${d.toLocaleString('en-GB', { timeZone: 'UTC', dateStyle: 'medium', timeStyle: 'short' })} UTC`;
};

export default function HazardMap() {
  const ref = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  const [on, setOn] = useState<Toggles>(DEFAULT_ON);
  const set = (key: keyof Toggles, value: boolean) => setOn((s) => ({ ...s, [key]: value }));
  const [open, setOpen] = useState(true);
  const [status, setStatus] = useState('Loading...');
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [hourIdx, setHourIdx] = useState(0);
  const [forecastNote, setForecastNote] = useState('');
  const [protectedInfo, setProtectedInfo] = useState<ProtectedInfo | null>(null);
  const [escapeNote, setEscapeNote] = useState('');
  const escapeRef = useRef(false);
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
        maxZoom: 12,
        renderWorldCopies: false,
        dragRotate: true,
        maxPitch: 0,
        pitchWithRotate: false,
      });
      mapRef.current = map;
      let timer: ReturnType<typeof setInterval>;
      let alive = true;
      let raf = 0;

      // Nur die Kartenmitte bleibt nahe Portugal, so beeinflusst es den Zoom nicht
      const clampCenter = () => {
        const c = map.getCenter();
        const lng = Math.min(Math.max(c.lng, AREA[0] - 5), AREA[2] + 5);
        const lat = Math.min(Math.max(c.lat, AREA[1] - 5), AREA[3] + 5);
        if (lng !== c.lng || lat !== c.lat) map.setCenter([lng, lat]);
      };
      map.on('move', clampCenter);

      // Kleinster Zoom: Portugal soll das Fenster noch zu etwa 60 % füllen
      const limitZoom = () => {
        const cam = map.cameraForBounds(LAND, { padding: 80 });
        if (cam?.zoom !== undefined) map.setMinZoom(Math.max(3.5, cam.zoom - 0.5));
      };
      limitZoom();
      map.on('resize', limitZoom);

      map.on('load', () => {
        // Alles außer Portugal wird in Wasserfarbe überdeckt. Die Fläche liegt unter den
        // Beschriftungen, die nur für Orte in Portugal gezeigt werden.
        const layers = map.getStyle().layers;
        const firstSymbol = layers.findIndex((l) => l.type === 'symbol');
        const firstId = layers[firstSymbol].id;
        layers.slice(firstSymbol).filter((l) => l.type !== 'symbol')
          .forEach((l) => map.moveLayer(l.id, firstId));
        map.addSource('mask', { type: 'geojson', data: '/portugal-mask.geojson' });
        map.addLayer({ id: 'mask', type: 'fill', source: 'mask', paint: {
          'fill-color': map.getPaintProperty('water', 'fill-color') ?? '#9db9fa',
          'fill-opacity': 1 } }, firstId);
        const labels = layers.filter((l) => l.type === 'symbol').map((l) => l.id);
        labels.forEach((id) => map.setLayoutProperty(id, 'visibility', 'none'));
        fetch('/portugal-area.geojson').then((r) => r.json()).then((area) => {
          labels.forEach((id) => {
            const old = map.getFilter(id);
            const within = ['within', area.geometry];
            // eslint-disable-next-line @typescript-eslint/no-explicit-any
            map.setFilter(id, (old ? ['all', old, within] : within) as any);
            map.setLayoutProperty(id, 'visibility', 'visible');
          });
        }).catch(() => {});

        // Schutzgebiete (Natura 2000): schräge Streifen, damit sie sich vom einfarbigen Wald abheben
        const hatch = document.createElement('canvas');
        hatch.width = hatch.height = 32;
        const g = hatch.getContext('2d')!;
        g.fillStyle = 'rgba(27, 122, 58, 0.12)';
        g.fillRect(0, 0, 32, 32);
        g.strokeStyle = 'rgba(27, 122, 58, 0.6)';
        g.lineWidth = 2.5;
        for (const o of [0]) {
          g.beginPath();
          g.moveTo(o, 32);
          g.lineTo(o + 32, 0);
          g.stroke();
        }
        map.addImage('protected-hatch', g.getImageData(0, 0, 32, 32), { pixelRatio: 2 });
        map.addSource('protected', { type: 'geojson', data: fc([]) });
        map.addLayer({ id: 'protected-fill', type: 'fill', source: 'protected',
          layout: { visibility: 'none' },
          paint: { 'fill-pattern': 'protected-hatch' } });
        map.addLayer({ id: 'protected-line', type: 'line', source: 'protected',
          layout: { visibility: 'none' },
          paint: { 'line-color': PROTECTED_COLOR, 'line-width': 1.5, 'line-opacity': 0.9 } });
        // Prognose-Zonen: helle mögliche Zone unten, kräftigere wahrscheinliche Zone darüber
        map.addSource('zones', { type: 'geojson', data: fc([]) });
        map.addLayer({ id: 'zones-possible', type: 'fill', source: 'zones',
          layout: { visibility: 'none' },
          paint: {
            'fill-color': '#fa5252', 'fill-opacity': 0.2 } });
        map.addLayer({ id: 'zones-core', type: 'fill', source: 'zones',
          layout: { visibility: 'none' },
          paint: { 'fill-color': '#e03131', 'fill-opacity': 0.3 } });

        // Fluchtroute und Orte
        map.addSource('route', { type: 'geojson', data: fc([]) });
        map.addLayer({ id: 'route-casing', type: 'line', source: 'route',
          filter: ['==', ['geometry-type'], 'LineString'],
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: { 'line-color': '#fff', 'line-width': 9 } });
        map.addLayer({ id: 'route-line', type: 'line', source: 'route',
          filter: ['==', ['geometry-type'], 'LineString'],
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: { 'line-color': '#2b8a3e', 'line-width': 5 } });
        map.addLayer({ id: 'route-start', type: 'circle', source: 'route',
          filter: ['==', ['geometry-type'], 'Point'],
          paint: { 'circle-radius': 7, 'circle-color': '#1c7ed6', 'circle-stroke-color': '#fff',
            'circle-stroke-width': 2 } });
        map.addSource('places', { type: 'geojson', data: fc([]) });
        map.addLayer({ id: 'places', type: 'circle', source: 'places',
          layout: { visibility: 'none' },
          paint: { 'circle-radius': 6, 'circle-stroke-color': '#fff', 'circle-stroke-width': 1.5,
            'circle-color': ['match', ['get', 'level'], 'red', PLACE_COLOR.red,
              'orange', PLACE_COLOR.orange, 'green', PLACE_COLOR.green, PLACE_COLOR.unknown] } });

        // Live-Ereignisse je Art: gruppiert und einzeln, sie liegen ganz oben
        for (const t of EVENT_TYPES) {
          const grp = `ev-${t.id}-grp`;
          map.addSource(grp, { type: 'geojson', data: fc([]), cluster: true, clusterRadius: 45,
            clusterMaxZoom: 9 });
          map.addSource(`ev-${t.id}-raw`, { type: 'geojson', data: fc([]) });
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
          const unclustered = ['!', ['has', 'point_count']];
          map.addLayer({ id: `ev-${t.id}-cluster`, type: 'circle', source: grp,
            filter: ['has', 'point_count'],
            paint: { 'circle-color': t.color, 'circle-opacity': 0.88, 'circle-stroke-color': '#fff',
              'circle-stroke-width': 2,
              'circle-radius': ['step', ['get', 'point_count'], 13, 10, 17, 50, 22, 200, 28] } });
          map.addLayer({ id: `ev-${t.id}-count`, type: 'symbol', source: grp,
            filter: ['has', 'point_count'],
            layout: { 'text-field': ['get', 'point_count_abbreviated'], 'text-size': 12,
              'text-font': ['Noto Sans Bold'], 'text-allow-overlap': true },
            paint: { 'text-color': '#fff' } });
          map.addLayer({ id: `ev-${t.id}-glow`, type: 'circle', source: grp,
            filter: unclustered as never, paint: glowPaint });
          map.addLayer({ id: `ev-${t.id}-pulse`, type: 'circle', source: grp,
            filter: ['all', unclustered, FRESH] as never, paint: pulsePaint });
          map.addLayer({ id: `ev-${t.id}-point`, type: 'circle', source: grp,
            filter: unclustered as never, paint: pointPaint });
          map.addLayer({ id: `ev-${t.id}-rawglow`, type: 'circle', source: `ev-${t.id}-raw`,
            layout: { visibility: 'none' }, paint: glowPaint });
          map.addLayer({ id: `ev-${t.id}-rawpulse`, type: 'circle', source: `ev-${t.id}-raw`,
            layout: { visibility: 'none' }, filter: FRESH as never, paint: pulsePaint });
          map.addLayer({ id: `ev-${t.id}-raw`, type: 'circle', source: `ev-${t.id}-raw`,
            layout: { visibility: 'none' }, paint: pointPaint });
        }
        setReady(true);

        // Sanft pulsierende Ringe um frische Ereignisse (aus bei "reduzierte Bewegung")
        const pulseIds = EVENT_TYPES.flatMap((t) => [`ev-${t.id}-pulse`, `ev-${t.id}-rawpulse`]);
        if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
          let last = 0;
          const tick = (now: number) => {
            raf = requestAnimationFrame(tick);
            if (now - last < 50) return;
            last = now;
            const p = (now % 2400) / 2400;
            for (const id of pulseIds) {
              map.setPaintProperty(id, 'circle-radius', 7 + p * 20);
              map.setPaintProperty(id, 'circle-opacity', (1 - p) * 0.55);
            }
          };
          raf = requestAnimationFrame(tick);
        }

        const load = async () => {
          try {
            const res = await fetch(`${API}/events`);
            if (!res.ok) throw new Error(String(res.status));
            const data = await res.json();
            const n: Record<string, number> = {};
            for (const t of EVENT_TYPES) {
              const feats = data.features.filter((f: { properties: { type: string } }) => f.properties.type === t.id);
              n[t.id] = feats.length;
              const nowMs = Date.now();
              for (const f of feats) {
                const a = Date.parse(f.properties.ts), b = Date.parse(f.properties.valid_until);
                f.properties.life = b > a ? Math.min(Math.max((nowMs - a) / (b - a), 0), 1) : 0;
              }
              (map.getSource(`ev-${t.id}-grp`) as GeoJSONSource).setData(fc(feats));
              (map.getSource(`ev-${t.id}-raw`) as GeoJSONSource).setData(fc(feats));
            }
            if (!alive) return;
            setCounts(n);
            setStatus(`Updated ${new Date().toLocaleTimeString('en-GB')}`);
          } catch {
            if (alive) setStatus('Data server not reachable');
          }
        };
        load();
        timer = setInterval(load, 60_000);
      });

      // Fluchtroute berechnen, bei fehlenden Straßendaten alle 10 Sekunden nachfragen
      const requestEscape = async (lng: number, lat: number, token: number) => {
        try {
          const res = await fetch(`${API}/escape?lat=${lat}&lon=${lng}`);
          if (!res.ok) throw new Error(String(res.status));
          const r = await res.json();
          if (!alive || token !== escapeToken.current) return;
          const feats: object[] = [{ type: 'Feature', properties: {},
            geometry: { type: 'Point', coordinates: [lng, lat] } }];
          if (r.state === 'ok') feats.push({ type: 'Feature', properties: {}, geometry: r.line });
          (map.getSource('route') as GeoJSONSource).setData(fc(feats));
          setEscapeNote(describeEscape(r));
        } catch {
          if (alive && token === escapeToken.current) setEscapeNote('Route service not available.');
        }
      };

      const clusterLayers = EVENT_TYPES.map((t) => `ev-${t.id}-cluster`);
      const pointLayers = EVENT_TYPES.flatMap((t) => [`ev-${t.id}-point`, `ev-${t.id}-raw`]);
      map.on('click', async (e) => {
        const has = (ids: string[]) => ids.filter((id) => map.getLayer(id));
        const grp = map.queryRenderedFeatures(e.point, { layers: has(clusterLayers) });
        if (grp.length) {
          const f = grp[0];
          const src = map.getSource(f.source) as GeoJSONSource;
          const zoom = await src.getClusterExpansionZoom(f.properties.cluster_id);
          map.easeTo({ center: (f.geometry as unknown as { coordinates: [number, number] }).coordinates,
            zoom: Math.min(zoom + 0.5, 12) });
          return;
        }
        const hit = map.queryRenderedFeatures(e.point, { layers: has(['places']) });
        if (hit.length) {
          const p = hit[0].properties as Place;
          showPopup(map, e.lngLat, p.name, [
            PLACE_LABEL[p.level] ?? p.level, leaveText(p), 'Not an official warning']);
          return;
        }
        if (escapeRef.current) {
          escapeToken.current += 1;
          setEscapeNote('Calculating route...');
          requestEscape(e.lngLat.lng, e.lngLat.lat, escapeToken.current);
          return;
        }
        const ev = map.queryRenderedFeatures(e.point, { layers: has(pointLayers) });
        if (ev.length) {
          const p = ev[0].properties as { type: string; severity: number; ts: string;
            valid_until: string; source: string; props: unknown };
          const t = EVENT_TYPES.find((x) => x.id === p.type);
          let extra = p.props as Record<string, unknown>;
          if (typeof extra === 'string') extra = JSON.parse(extra);
          const detail = [extra?.place, extra?.name].filter((x) => typeof x === 'string') as string[];
          showPopup(map, e.lngLat, t?.short ?? p.type, [
            ...detail, `Strength: ${Number(p.severity).toFixed(1)}`, `Time: ${fmtTime(p.ts)}`,
            `Valid until: ${fmtTime(p.valid_until)}`, `Source: ${p.source}`]);
          return;
        }
        const area = map.queryRenderedFeatures(e.point, { layers: has(['protected-fill']) });
        if (area.length) {
          const p = area[0].properties as { name: string; code: string };
          showPopup(map, e.lngLat, p.name, [`Code: ${p.code}`, 'Natura 2000 protected area']);
        }
      });
      for (const id of [...clusterLayers, 'places']) {
        map.on('mouseenter', id, () => { map.getCanvas().style.cursor = 'pointer'; });
        map.on('mouseleave', id, () => { map.getCanvas().style.cursor = ''; });
      }
      stop = () => { alive = false; clearInterval(timer); cancelAnimationFrame(raf); mapRef.current = null; map.remove(); };
    });
    return () => { off = true; stop?.(); };
  }, []);

  // Ereignisse ein- und ausblenden, gruppiert oder einzeln
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const t of EVENT_TYPES) {
      const show = on[t.key];
      for (const s of LAYER_SUFFIX) {
        map.setLayoutProperty(`ev-${t.id}-${s}`, 'visibility', show && on.group ? 'visible' : 'none');
      }
      for (const s of RAW_SUFFIX) {
        map.setLayoutProperty(`ev-${t.id}-${s}`, 'visibility', show && !on.group ? 'visible' : 'none');
      }
    }
  }, [ready, on]);

  // Ebenen ein- und ausblenden
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const id of ['zones-possible', 'zones-core']) {
      map.setLayoutProperty(id, 'visibility', on.forecast ? 'visible' : 'none');
    }
    map.setLayoutProperty('places', 'visibility', on.warn ? 'visible' : 'none');
    for (const id of ['protected-fill', 'protected-line']) {
      map.setLayoutProperty(id, 'visibility', on.protectedAreas ? 'visible' : 'none');
    }
  }, [ready, on]);

  // Zeitpunkt der Prognose
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const [id, b] of [['zones-possible', 'possible'], ['zones-core', 'core']]) {
      map.setFilter(id, ['all', ['==', ['get', 'hours'], HOURS[hourIdx]], ['==', ['get', 'band'], b]]);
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
        (map.getSource('zones') as GeoJSONSource).setData(zones);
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

  // Fluchtroute: Klick-Modus und Aufräumen
  useEffect(() => {
    escapeRef.current = on.escape;
    escapeToken.current += 1;
    const map = mapRef.current;
    if (!on.escape && map && ready) (map.getSource('route') as GeoJSONSource).setData(fc([]));
  }, [ready, on.escape]);

  // Orts-Warnungen laden, solange sie eingeschaltet sind, und neu, wenn sich die Brände ändern
  const fireCount = counts.fire ?? 0;
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    if (!on.warn) { (map.getSource('places') as GeoJSONSource).setData(fc([])); return; }
    let alive = true;
    let t: ReturnType<typeof setTimeout>;
    const load = async () => {
      let next = 60_000;
      try {
        const res = await fetch(`${API}/warnings`);
        if (!res.ok) throw new Error(String(res.status));
        const r = await res.json();
        if (!alive) return;
        if (r.state === 'computing') {
          next = 10_000;
          (map.getSource('places') as GeoJSONSource).setData(fc([]));
          setWarnNote('Calculating warnings...');
        } else if (r.state === 'unavailable') {
          (map.getSource('places') as GeoJSONSource).setData(fc([]));
          setWarnNote('Warnings currently unavailable.');
        } else if (r.state === 'no_fire') {
          setWarnNote('No active fire, so no village is at risk.');
        } else {
          const list: Place[] = r.places;
          (map.getSource('places') as GeoJSONSource).setData(fc(list.map((p) => ({
            type: 'Feature', properties: p, geometry: { type: 'Point', coordinates: [p.lon, p.lat] } }))));
          const bad = list.filter((p) => p.level === 'red' || p.level === 'orange').length;
          setWarnNote(`${bad} of ${list.length} nearby places may be cut off soon. Click a place for details.`);
        }
      } catch {
        if (alive) setWarnNote('Warnings not available.');
      }
      if (alive) t = setTimeout(load, next);
    };
    load();
    return () => { alive = false; clearTimeout(t); };
  }, [ready, on.warn, fireCount]);

  // Schutzgebiete einmal laden, wenn die Ebene zum ersten Mal an ist
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !on.protectedAreas) return;
    let alive = true;
    fetch(`${API}/protected`).then((r) => r.json()).then((r) => {
      if (alive) (map.getSource('protected') as GeoJSONSource).setData(r.geojson);
    }).catch(() => {});
    return () => { alive = false; };
  }, [ready, on.protectedAreas]);

  // Warnung: eine mögliche Feuerzone kann ein Schutzgebiet erreichen
  const alerts = uniqueAlerts(protectedInfo?.available ? protectedInfo.alerts : []);

  return (
    <div style={{ position: 'relative', width: '100%', height: '100vh' }}>
      <div ref={ref} style={{ width: '100%', height: '100%' }} />
      <StatusBar counts={counts} status={status}
        alert={alerts.length > 0 ? `${alertText(alerts[0])}${alerts.length > 1 ? ` · ${alerts.length - 1} more` : ''}` : ''} />
      <LayerPanel on={on} set={set} counts={counts} hourIdx={hourIdx} setHourIdx={setHourIdx}
        forecastNote={forecastNote} protectedInfo={protectedInfo} escapeNote={escapeNote}
        warnNote={warnNote} status={status} open={open} setOpen={setOpen} />
    </div>
  );
}
