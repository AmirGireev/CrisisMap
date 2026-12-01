// Live-Karte von Portugal mit Bränden, Erdbeben und Unwettern, die jede Minute neu lädt.
'use client';
import { useEffect, useRef, useState } from 'react';
import { Map as MapLibreMap, setWorkerUrl, type GeoJSONSource } from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';

// Nötig für Next.js: Worker-Datei explizit angeben
setWorkerUrl(new URL('maplibre-gl/dist/maplibre-gl-worker.mjs', import.meta.url).href);

const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000';

// Gebiet (west, süd, ost, nord), gleich wie BBOX_SEA im Backend
const AREA = [-13.0, 35.0, -5.5, 43.0];

const LEGEND = [
  { color: '#e8590c', label: 'Wildfire hotspot (satellite)' },
  { color: '#1c7ed6', label: 'Earthquake' },
  { color: '#7048e8', label: 'Storm risk (forecast estimate)' },
];

export default function HazardMap() {
  const ref = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState('Loading...');

  useEffect(() => {
    const map = new MapLibreMap({
      container: ref.current!,
      style: 'https://tiles.openfreemap.org/styles/liberty',
      center: [-8.0, 39.6],
      zoom: 6,
      // Muss größer als das Fenster sein, sonst lässt sich die Karte nicht verschieben
      maxBounds: [[-30.0, 25.0], [10.0, 55.0]],
      minZoom: 5.5,
    });
    let timer: ReturnType<typeof setInterval>;
    let alive = true;

    // Gebiet plus halbe Fensterbreite/-höhe als Rand, so bleibt Portugal immer erreichbar
    const limitPan = () => {
      const b = map.getBounds();
      const dx = (b.getEast() - b.getWest()) / 2;
      const dy = (b.getNorth() - b.getSouth()) / 2;
      map.setMaxBounds([[AREA[0] - dx, AREA[1] - dy], [AREA[2] + dx, AREA[3] + dy]]);
    };
    map.on('zoomend', limitPan);
    map.on('resize', limitPan);

    map.on('load', () => {
      limitPan();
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
      // Graue Fläche über allem außerhalb Portugals und des Küstenmeers
      map.addSource('mask', { type: 'geojson',
        data: { type: 'FeatureCollection', features: [] } });
      map.addLayer({ id: 'mask', type: 'fill', source: 'mask',
        paint: { 'fill-color': '#e9ecef', 'fill-opacity': 1 } }, 'events');
      fetch(`${API}/region`).then((r) => r.json()).then((d) => {
        (map.getSource('mask') as GeoJSONSource).setData(d);
      }).catch(() => {});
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
    return () => { alive = false; clearInterval(timer); map.remove(); };
  }, []);

  return (
    <div style={{ position: 'relative', width: '100%', height: '100vh' }}>
      <div ref={ref} style={{ width: '100%', height: '100%' }} />
      <div style={{ position: 'absolute', left: 12, bottom: 12, maxWidth: 300, padding: '10px 12px',
        background: 'rgba(255,255,255,0.92)', color: '#212529', borderRadius: 8, fontSize: 12,
        lineHeight: 1.4, boxShadow: '0 1px 4px rgba(0,0,0,0.3)' }}>
        <strong>Portugal live map</strong>
        {LEGEND.map((l) => (
          <div key={l.label} style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 4 }}>
            <span style={{ width: 10, height: 10, borderRadius: '50%', background: l.color }} />
            {l.label}
          </div>
        ))}
        <div style={{ marginTop: 6, color: '#495057' }}>{status}</div>
        <div style={{ marginTop: 6, color: '#495057' }}>
          Estimates only. Not an official warning: follow the fire service and civil protection.
        </div>
      </div>
    </div>
  );
}
