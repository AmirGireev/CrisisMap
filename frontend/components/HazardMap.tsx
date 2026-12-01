// Live-Karte von Portugal mit Bränden, Erdbeben, Unwettern, Brand-Prognose und Tier-Alarm.
'use client';
import { useEffect, useRef, useState } from 'react';
import { Map as MapLibreMap, setWorkerUrl, type GeoJSONSource } from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';

// Nötig für Next.js: Worker-Datei explizit angeben
setWorkerUrl(new URL('maplibre-gl/dist/maplibre-gl-worker.mjs', import.meta.url).href);

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

// Gebiet (west, süd, ost, nord), gleich wie BBOX_SEA im Backend
const AREA = [-13.0, 35.0, -5.5, 43.0];
// Festland (west, süd, ost, nord), bestimmt den kleinsten erlaubten Zoom
const LAND: [[number, number], [number, number]] = [[-9.6, 36.9], [-6.1, 42.2]];

// Vorhersagezeitpunkte der Brand-Prognose (Stunden)
const HOURS = [0, 3, 6, 12];
const HOUR_LABELS = ['Now', '+3 h', '+6 h', '+12 h'];

type Species = { name: string; sightings: number; category: string };
type WildlifeZone = { cluster: string; hours: number; level: string; incomplete: boolean;
  species: Species[] };
type Wildlife = { level: string; incomplete: boolean; zones: WildlifeZone[] };

const LEVELS = [
  { id: 'low', label: 'Low', color: '#74c0fc' },
  { id: 'watch', label: 'Monitor', color: '#fab005' },
  { id: 'critical', label: 'Critical', color: '#f76707' },
  { id: 'highly_critical', label: 'Highly critical', color: '#c92a2a' },
];
const LEVEL_LABEL: Record<string, string> = Object.fromEntries(
  [...LEVELS.map((l) => [l.id, l.label]), ['unknown', 'Unknown']]);
const CATEGORY_LABEL: Record<string, string> = {
  CR: 'critically endangered', EN: 'endangered', VU: 'vulnerable' };

const LEGEND = [
  { color: '#e8590c', label: 'Wildfire hotspot (satellite)' },
  { color: '#1c7ed6', label: 'Earthquake' },
  { color: '#7048e8', label: 'Storm risk (forecast estimate)' },
];

export default function HazardMap() {
  const ref = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const [status, setStatus] = useState('Loading...');
  const [ready, setReady] = useState(false);
  // Prognose-Ebene ist standardmäßig aus
  const [forecastOn, setForecastOn] = useState(false);
  const [hourIdx, setHourIdx] = useState(1);
  const [forecastNote, setForecastNote] = useState('');
  // Tier-Ebene ist standardmäßig aus
  const [wildlifeOn, setWildlifeOn] = useState(false);
  const [wildlife, setWildlife] = useState<Wildlife | null>(null);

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
      map.addSource('events', { type: 'geojson',
        data: { type: 'FeatureCollection', features: [] } });
      map.addLayer({
        id: 'events', type: 'circle', source: 'events',
        paint: {
          'circle-radius': ['interpolate', ['linear'], ['get', 'severity'], 0, 4, 10, 12],
          'circle-color': ['match', ['get', 'type'],
            'fire', '#e8590c', 'earthquake', '#1c7ed6', 'storm', '#7048e8', '#868e96'],
          'circle-opacity': 0.8,
        },
      });
      // Alles außer Portugal wird in Wasserfarbe überdeckt. Die Fläche liegt unter den
      // Beschriftungen, die nur für Orte in Portugal gezeigt werden.
      const layers = map.getStyle().layers;
      const firstSymbol = layers.findIndex((l) => l.type === 'symbol');
      const firstId = layers[firstSymbol].id;
      layers.slice(firstSymbol).filter((l) => l.type !== 'symbol' && l.id !== 'events')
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
      // Prognose-Zonen: helle mögliche Zone unten, kräftigere wahrscheinliche Zone darüber
      map.addSource('zones', { type: 'geojson',
        data: { type: 'FeatureCollection', features: [] } });
      map.addLayer({ id: 'zones-possible', type: 'fill', source: 'zones',
        layout: { visibility: 'none' },
        paint: {
          // Ohne Tier-Ebene bleibt die Zone rot, mit Tier-Ebene zeigt die Farbe die Stufe
          'fill-color': ['match', ['coalesce', ['get', 'level'], 'none'],
            'highly_critical', '#c92a2a', 'critical', '#f76707', 'watch', '#fab005',
            'low', '#74c0fc', 'unknown', '#adb5bd', '#fa5252'],
          'fill-opacity': 0.2 } }, 'events');
      map.addLayer({ id: 'zones-core', type: 'fill', source: 'zones',
        layout: { visibility: 'none' },
        paint: { 'fill-color': '#e03131', 'fill-opacity': 0.3 } }, 'events');
      setReady(true);
      const load = async () => {
        try {
          const res = await fetch(`${API}/events`);
          if (!res.ok) throw new Error(String(res.status));
          const data = await res.json();
          (map.getSource('events') as GeoJSONSource).setData(data);
          if (alive) setStatus(`${data.features.length} events · updated ${new Date().toLocaleTimeString('en-GB')}`);
        } catch {
          if (alive) setStatus('Data server not reachable');
        }
      };
      load();
      timer = setInterval(load, 60_000);
    });
    return () => { alive = false; clearInterval(timer); mapRef.current = null; map.remove(); };
  }, []);

  // Prognose ein- oder ausblenden
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const id of ['zones-possible', 'zones-core']) {
      map.setLayoutProperty(id, 'visibility', forecastOn ? 'visible' : 'none');
    }
  }, [ready, forecastOn]);

  // Zeitpunkt wählen
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const [id, b] of [['zones-possible', 'possible'], ['zones-core', 'core']]) {
      map.setFilter(id, ['all', ['==', ['get', 'hours'], HOURS[hourIdx]], ['==', ['get', 'band'], b]]);
    }
  }, [ready, hourIdx]);

  // Prognose (und Tiere) nur laden, solange sie eingeschaltet sind
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !forecastOn) return;
    let alive = true;
    const load = async () => {
      try {
        const res = await fetch(`${API}/${wildlifeOn ? 'wildlife' : 'forecast'}`);
        if (!res.ok) throw new Error(String(res.status));
        const json = await res.json();
        const geo = wildlifeOn ? json.geojson : json;
        (map.getSource('zones') as GeoJSONSource).setData(geo);
        const n = new Set(geo.features.map((f: { properties: { cluster: string } }) => f.properties.cluster)).size;
        if (!alive) return;
        if (wildlifeOn) setWildlife(json);
        setForecastNote(n === 0 ? 'No active fires to forecast' : `${n} fire cluster${n > 1 ? 's' : ''}`);
      } catch {
        if (alive) setForecastNote(wildlifeOn ? 'Wildlife data not available' : 'Forecast not available');
      }
    };
    load();
    const t = setInterval(load, 60_000);
    return () => { alive = false; clearInterval(t); };
  }, [ready, forecastOn, wildlifeOn]);

  // Alarm: hochkritische Zonen in irgendeinem Zeitraum
  const alarmZones = wildlife ? wildlife.zones.filter((z) => z.level === 'highly_critical') : [];
  const alarmFrom = alarmZones.length ? Math.min(...alarmZones.map((z) => z.hours)) : 0;
  const alarmSpecies = [...new Set(alarmZones.flatMap((z) => z.species
    .filter((x) => x.category === 'CR' || x.category === 'EN').map((x) => x.name)))];
  const shown = wildlife ? wildlife.zones.filter((z) => z.hours === HOURS[hourIdx]) : [];

  return (
    <div style={{ position: 'relative', width: '100%', height: '100vh' }}>
      <div ref={ref} style={{ width: '100%', height: '100%' }} />
      {alarmZones.length > 0 && (
        <div role="alert" style={{ position: 'absolute', top: 12, left: '50%', transform: 'translateX(-50%)',
          maxWidth: 560, padding: '10px 14px', background: '#c92a2a', color: '#fff', borderRadius: 8,
          fontSize: 13, lineHeight: 1.4, boxShadow: '0 2px 8px rgba(0,0,0,0.4)' }}>
          <strong>Highly critical for wildlife.</strong>{' '}
          Endangered species ({alarmSpecies.join(', ')}) may live in the possible fire zone{' '}
          {alarmFrom === 0 ? 'now' : `within ${alarmFrom} h`}. Estimate from sighting data, not a live count.
        </div>
      )}
      <div style={{ position: 'absolute', left: 12, bottom: 12, width: 300, maxHeight: '75vh', overflowY: 'auto', padding: '10px 12px',
        background: 'rgba(255,255,255,0.92)', color: '#212529', borderRadius: 8, fontSize: 12, colorScheme: 'light',
        lineHeight: 1.4, boxShadow: '0 1px 4px rgba(0,0,0,0.3)' }}>
        <strong>Portugal live map</strong>
        {LEGEND.map((l) => (
          <div key={l.label} style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 4 }}>
            <span style={{ width: 10, height: 10, borderRadius: '50%', background: l.color }} />
            {l.label}
          </div>
        ))}
        <label style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 8, cursor: 'pointer' }}>
          <input type="checkbox" checked={forecastOn} onChange={(e) => {
            setForecastOn(e.target.checked);
            if (!e.target.checked) { setWildlifeOn(false); setWildlife(null); }
          }} />
          Fire spread forecast (estimate)
        </label>
        {forecastOn && (
          <div style={{ marginTop: 4 }}>
            <input type="range" min={0} max={HOURS.length - 1} step={1} value={hourIdx}
              onChange={(e) => setHourIdx(Number(e.target.value))} style={{ width: '100%' }}
              aria-label="Forecast time" />
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              {HOUR_LABELS.map((l) => <span key={l}>{l}</span>)}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 4 }}>
              <span style={{ width: 10, height: 10, background: 'rgba(224,49,49,0.55)' }} />
              Likely zone (estimate)
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 2 }}>
              <span style={{ width: 10, height: 10, background: 'rgba(250,82,82,0.3)' }} />
              Possible zone (estimate)
            </div>
            <div style={{ marginTop: 2, color: '#495057' }}>{forecastNote} · Wind data: Open-Meteo</div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 8, cursor: 'pointer' }}>
              <input type="checkbox" checked={wildlifeOn} onChange={(e) => {
                setWildlifeOn(e.target.checked);
                if (!e.target.checked) setWildlife(null);
              }} />
              Wildlife in danger zones (estimate)
            </label>
            {wildlifeOn && (
              <div style={{ marginTop: 4 }}>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: '2px 8px' }}>
                  {LEVELS.map((l) => (
                    <span key={l.id} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                      <span style={{ width: 10, height: 10, background: l.color }} />{l.label}
                    </span>
                  ))}
                </div>
                {!wildlife && <div style={{ marginTop: 4, color: '#495057' }}>Loading wildlife data...</div>}
                {shown.map((z, i) => (
                  <div key={z.cluster + z.hours} style={{ marginTop: 6 }}>
                    <strong>Fire cluster {i + 1}, {HOUR_LABELS[hourIdx]}: {LEVEL_LABEL[z.level] ?? z.level}</strong>
                    {z.incomplete && <span style={{ color: '#e67700' }}> (data incomplete, still loading)</span>}
                    {z.species.length === 0 && <div style={{ color: '#495057' }}>No threatened species recorded</div>}
                    {z.species.map((x) => (
                      <div key={x.name + x.category}>
                        <em>{x.name}</em> · {x.sightings} sightings · {CATEGORY_LABEL[x.category] ?? x.category}
                      </div>
                    ))}
                  </div>
                ))}
                <div style={{ marginTop: 4, color: '#495057' }}>
                  Estimate from past sightings (GBIF, since 2015), not a live count.
                </div>
              </div>
            )}
          </div>
        )}
        <div style={{ marginTop: 6, color: '#495057' }}>{status}</div>
        <div style={{ marginTop: 6, color: '#495057' }}>
          Estimates only. Not an official warning: follow the fire service and civil protection.
        </div>
      </div>
    </div>
  );
}
