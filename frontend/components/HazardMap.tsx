// Live-Karte von Portugal mit Ereignissen, Prognose, Tier-Ebenen, Fluchtrouten und Orts-Warnungen.
'use client';
import { useEffect, useRef, useState } from 'react';
import { Map as MapLibreMap, Popup, setWorkerUrl, type GeoJSONSource } from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import LayerPanel from './LayerPanel';
import {
  API, AREA, CATEGORY_LABEL, DEFAULT_ON, EVENT_TYPES, HAB_COLOR, HOURS, LAND, PLACE_COLOR, PROTECTED_COLOR,
  PLACE_LABEL, describeEscape, fc, type HabitatInfo, type Place, type Refuge, type Species,
  type Toggles, type Wildlife,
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

const LAYER_SUFFIX = ['cluster', 'count', 'point'];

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
  const [hourIdx, setHourIdx] = useState(1);
  const [forecastNote, setForecastNote] = useState('');
  const [wildlife, setWildlife] = useState<Wildlife | null>(null);
  const [refuges, setRefuges] = useState<Refuge[]>([]);
  const [refugeNote, setRefugeNote] = useState('');
  const [escapeNote, setEscapeNote] = useState('');
  const escapeRef = useRef(false);
  const escapeToken = useRef(0);
  const [warnNote, setWarnNote] = useState('');
  const [habitat, setHabitat] = useState<HabitatInfo | null>(null);
  const [species, setSpecies] = useState('');

  useEffect(() => {
    const map = new MapLibreMap({
      container: ref.current!,
      style: 'https://tiles.openfreemap.org/styles/liberty',
      center: [-8.0, 39.6],
      zoom: 6,
      maxZoom: 12,
      renderWorldCopies: false,
    });
    mapRef.current = map;
    let timer: ReturnType<typeof setInterval>;
    let alive = true;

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

      // Schutzgebiete und Lebensraum stark gefährdeter Tiere, von unten nach oben
      map.addSource('protected', { type: 'geojson', data: fc([]) });
      map.addLayer({ id: 'protected-fill', type: 'fill', source: 'protected',
        layout: { visibility: 'none' },
        paint: { 'fill-color': PROTECTED_COLOR, 'fill-opacity': 0.14 } });
      map.addLayer({ id: 'protected-line', type: 'line', source: 'protected',
        layout: { visibility: 'none' },
        paint: { 'line-color': PROTECTED_COLOR, 'line-width': 1.2, 'line-opacity': 0.8 } });
      map.addSource('habitat', { type: 'geojson', data: fc([]) });
      map.addLayer({ id: 'hab', type: 'fill', source: 'habitat', layout: { visibility: 'none' },
        paint: { 'fill-color': HAB_COLOR,
          'fill-opacity': ['interpolate', ['linear'], ['get', 'en'], 5, 0.3, 60, 0.65] } });
      map.addLayer({ id: 'hab-line', type: 'line', source: 'habitat', layout: { visibility: 'none' },
        paint: { 'line-color': HAB_COLOR, 'line-width': 1.5 } });

      // Prognose-Zonen: helle mögliche Zone unten, kräftigere wahrscheinliche Zone darüber
      map.addSource('zones', { type: 'geojson', data: fc([]) });
      map.addLayer({ id: 'zones-possible', type: 'fill', source: 'zones',
        layout: { visibility: 'none' },
        paint: {
          // Rot, orange wenn die Zone ein Schutzgebiet trifft, dunkelrot bei hoher Gefahr
          'fill-color': ['match', ['coalesce', ['get', 'level'], 'none'],
            'highly_critical', '#c92a2a', 'critical', '#f76707', '#fa5252'],
          'fill-opacity': 0.2 } });
      map.addLayer({ id: 'zones-core', type: 'fill', source: 'zones',
        layout: { visibility: 'none' },
        paint: { 'fill-color': '#e03131', 'fill-opacity': 0.3 } });

      // Rückzugsgebiete, Fluchtroute und Orte
      map.addSource('refuge', { type: 'geojson', data: fc([]) });
      map.addLayer({ id: 'refuge-line', type: 'line', source: 'refuge',
        layout: { visibility: 'none' },
        paint: { 'line-color': '#2b8a3e', 'line-width': 3, 'line-dasharray': [2, 2] } });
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
          'circle-color': ['match', ['get', 'status_now'], 'dead_end', PLACE_COLOR.dead_end,
            'tight', PLACE_COLOR.tight, 'ok', PLACE_COLOR.ok, PLACE_COLOR.unknown] } });

      // Live-Ereignisse je Art: gruppiert und einzeln, sie liegen ganz oben
      for (const t of EVENT_TYPES) {
        const grp = `ev-${t.id}-grp`;
        map.addSource(grp, { type: 'geojson', data: fc([]), cluster: true, clusterRadius: 45,
          clusterMaxZoom: 9 });
        map.addSource(`ev-${t.id}-raw`, { type: 'geojson', data: fc([]) });
        const pointPaint = {
          'circle-radius': ['interpolate', ['linear'], ['get', 'severity'], 0, 4, 10, 12],
          'circle-color': t.color, 'circle-opacity': 0.85, 'circle-stroke-color': '#fff',
          'circle-stroke-width': 1 } as never;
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
        map.addLayer({ id: `ev-${t.id}-point`, type: 'circle', source: grp,
          filter: ['!', ['has', 'point_count']], paint: pointPaint });
        map.addLayer({ id: `ev-${t.id}-raw`, type: 'circle', source: `ev-${t.id}-raw`,
          layout: { visibility: 'none' }, paint: pointPaint });
      }
      setReady(true);

      const load = async () => {
        try {
          const res = await fetch(`${API}/events`);
          if (!res.ok) throw new Error(String(res.status));
          const data = await res.json();
          const n: Record<string, number> = {};
          for (const t of EVENT_TYPES) {
            const feats = data.features.filter((f: { properties: { type: string } }) => f.properties.type === t.id);
            n[t.id] = feats.length;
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
        if (r.state === 'preparing') setTimeout(() => requestEscape(lng, lat, token), 10_000);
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
          PLACE_LABEL[p.status_now] ?? p.status_now,
          p.latest_departure_h == null || String(p.latest_departure_h) === 'null'
            ? 'No safe departure time found' : `Leave within ${p.latest_departure_h} h at the latest`,
          'Estimate, not an official warning']);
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
      const hab = map.queryRenderedFeatures(e.point, { layers: has(['hab']) });
      if (hab.length) {
        let sp = hab[0].properties.species as unknown;
        if (typeof sp === 'string') sp = JSON.parse(sp);
        let ar = hab[0].properties.areas as unknown;
        if (typeof ar === 'string') ar = JSON.parse(ar);
        showPopup(map, e.lngLat, 'Endangered species reported here',
          (sp as Species[]).map((x) =>
            `${x.name} · ${x.sightings} sightings · ${CATEGORY_LABEL[x.category] ?? x.category}`)
            .concat(`Protected area: ${(ar as string[]).join(', ')}`,
              'Estimate from past sightings, not a live count'));
      }
    });
    for (const id of [...clusterLayers, 'places']) {
      map.on('mouseenter', id, () => { map.getCanvas().style.cursor = 'pointer'; });
      map.on('mouseleave', id, () => { map.getCanvas().style.cursor = ''; });
    }
    return () => { alive = false; clearInterval(timer); mapRef.current = null; map.remove(); };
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
      map.setLayoutProperty(`ev-${t.id}-raw`, 'visibility', show && !on.group ? 'visible' : 'none');
    }
  }, [ready, on]);

  // Ebenen ein- und ausblenden
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const id of ['zones-possible', 'zones-core']) {
      map.setLayoutProperty(id, 'visibility', on.forecast ? 'visible' : 'none');
    }
    map.setLayoutProperty('refuge-line', 'visibility', on.alerts ? 'visible' : 'none');
    map.setLayoutProperty('places', 'visibility', on.warn ? 'visible' : 'none');
    for (const id of ['hab', 'hab-line']) {
      map.setLayoutProperty(id, 'visibility', on.habitat ? 'visible' : 'none');
    }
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

  // Prognose und Gefahr für Schutzgebiete laden, solange Zonen oder Alarm gebraucht werden
  const needZones = on.forecast || on.alerts;
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !needZones) return;
    let alive = true;
    const load = async () => {
      try {
        const res = await fetch(`${API}/wildlife`);
        if (!res.ok) throw new Error(String(res.status));
        const json = await res.json();
        (map.getSource('zones') as GeoJSONSource).setData(json.geojson);
        const n = new Set(json.geojson.features.map((f: { properties: { cluster: string } }) => f.properties.cluster)).size;
        if (!alive) return;
        setWildlife(json);
        setForecastNote(n === 0 ? 'No active fires to forecast' : `${n} fire cluster${n > 1 ? 's' : ''}`);
      } catch {
        if (alive) setForecastNote('Forecast not available');
      }
    };
    load();
    const t = setInterval(load, 60_000);
    return () => { alive = false; clearInterval(t); };
  }, [ready, needZones]);

  // Fluchtroute: Klick-Modus und Aufräumen
  useEffect(() => {
    escapeRef.current = on.escape;
    escapeToken.current += 1;
    const map = mapRef.current;
    if (!on.escape && map && ready) (map.getSource('route') as GeoJSONSource).setData(fc([]));
  }, [ready, on.escape]);

  // Orts-Warnungen laden, solange sie eingeschaltet sind
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    if (!on.warn) { (map.getSource('places') as GeoJSONSource).setData(fc([])); return; }
    let alive = true;
    let t: ReturnType<typeof setTimeout>;
    const load = async () => {
      let next = 120_000;
      try {
        const res = await fetch(`${API}/warnings`);
        if (!res.ok) throw new Error(String(res.status));
        const r = await res.json();
        if (!alive) return;
        if (r.state === 'preparing') {
          next = 10_000;
          setWarnNote(`Preparing road data (first time only, can take several minutes): ${r.ready} of ${r.total} map tiles ready.`);
        } else if (r.state === 'no_fire') {
          setWarnNote('No active fire, so no village is at risk.');
        } else {
          const list: Place[] = r.places;
          (map.getSource('places') as GeoJSONSource).setData(fc(list.map((p) => ({
            type: 'Feature', properties: p, geometry: { type: 'Point', coordinates: [p.lon, p.lat] } }))));
          const bad = list.filter((p) => p.status_now === 'dead_end' || p.status_now === 'tight'
            || p.latest_departure_h === null || p.latest_departure_h < 3).length;
          setWarnNote(`${bad} of ${list.length} nearby places may be cut off soon. Click a place for details.`);
        }
      } catch {
        if (alive) setWarnNote('Warnings not available.');
      }
      if (alive) t = setTimeout(load, next);
    };
    load();
    return () => { alive = false; clearTimeout(t); };
  }, [ready, on.warn]);

  // Rückzugsgebiete für Tiere
  useEffect(() => {
    if (!ready || !on.alerts) return;
    let alive = true;
    const load = async () => {
      try {
        const res = await fetch(`${API}/refuge`);
        if (!res.ok) throw new Error(String(res.status));
        const r = await res.json();
        if (!alive) return;
        setRefuges(r.refuges);
        setRefugeNote(r.available === false ? 'Refuge data (Natura 2000) not installed yet.' : '');
      } catch {
        if (alive) setRefugeNote('Refuge data not available.');
      }
    };
    load();
    const t = setInterval(load, 60_000);
    return () => { alive = false; clearInterval(t); };
  }, [ready, on.alerts]);

  // Tier-Gebiete laden, solange eine der beiden Ebenen an ist
  const needHabitat = on.habitat;
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !needHabitat) return;
    let alive = true;
    let t: ReturnType<typeof setTimeout>;
    const load = async () => {
      let next = 300_000;
      try {
        const res = await fetch(`${API}/habitat`);
        if (!res.ok) throw new Error(String(res.status));
        const r = await res.json();
        if (!alive) return;
        (map.getSource('habitat') as GeoJSONSource).setData(r.geojson);
        setHabitat({ available: r.available, done: r.done, total: r.total, filling: r.filling,
          species: r.species });
        if (r.filling) next = 10_000;
      } catch {
        next = 30_000;
      }
      if (alive) t = setTimeout(load, next);
    };
    load();
    return () => { alive = false; clearTimeout(t); };
  }, [ready, needHabitat]);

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

  // Art-Filter für die Tier-Gebiete
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const f = (species ? ['in', species, ['array', ['get', 'names']]] : ['>', ['get', 'en'], 0]) as never;
    map.setFilter('hab', f);
    map.setFilter('hab-line', f);
  }, [ready, species]);

  // Rückzugsgebiete nur dort zeigen, wo die Tierstufe kritisch oder höher ist
  const risky = new Set(wildlife ? wildlife.zones
    .filter((z) => z.level === 'critical' || z.level === 'highly_critical').map((z) => z.cluster) : []);
  const refugeShown = refuges.filter((r) => risky.has(r.cluster));
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    (map.getSource('refuge') as GeoJSONSource).setData(fc(refugeShown.map((r) => ({
      type: 'Feature', properties: { name: r.name }, geometry: r.line }))));
  }, [ready, refuges, wildlife]); // eslint-disable-line react-hooks/exhaustive-deps

  // Alarm: hohe Gefahr in irgendeinem Zeitraum, erscheint automatisch
  const alarmZones = on.alerts && wildlife
    ? wildlife.zones.filter((z) => z.level === 'highly_critical') : [];
  const alarmFrom = alarmZones.length ? Math.min(...alarmZones.map((z) => z.hours)) : 0;
  const alarmSpecies = [...new Set(alarmZones.flatMap((z) => z.species.map((x) => x.name)))];
  const alarmAreas = [...new Set(alarmZones.flatMap((z) => z.areas))];

  return (
    <div style={{ position: 'relative', width: '100%', height: '100vh' }}>
      <div ref={ref} style={{ width: '100%', height: '100%' }} />
      {alarmZones.length > 0 && (
        <div role="alert" style={{ position: 'absolute', top: 12, left: 12, maxWidth: 'min(520px, calc(100vw - 400px))',
          padding: '10px 14px', background: '#c92a2a', color: '#fff', borderRadius: 12, fontSize: 13,
          lineHeight: 1.4, boxShadow: '0 4px 14px rgba(0,0,0,0.35)' }}>
          <strong>High danger for wildlife.</strong>{' '}
          A fire may reach protected habitat ({alarmAreas.slice(0, 3).join(', ')}) of endangered
          species ({alarmSpecies.slice(0, 3).join(', ')}) {alarmFrom === 0 ? 'now' : `within ${alarmFrom} h`}.
          Estimate from sighting data, not a live count.
        </div>
      )}
      <LayerPanel on={on} set={set} counts={counts} hourIdx={hourIdx} setHourIdx={setHourIdx}
        forecastNote={forecastNote} wildlife={wildlife} refugeShown={refugeShown}
        refugeNote={refugeNote} escapeNote={escapeNote} warnNote={warnNote} habitat={habitat}
        species={species} setSpecies={setSpecies} status={status} open={open} setOpen={setOpen} />
    </div>
  );
}
