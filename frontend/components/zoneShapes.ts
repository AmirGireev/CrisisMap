// Hilfen für schönere Prognose-Zonen: weicher Verlauf nach innen und gestrichelte Umrisse je Zeitpunkt.
type Geo = { type: string; coordinates: unknown };
type Feature = { type: 'Feature'; geometry: Geo; properties: Record<string, unknown> };
export type Collection = { type: 'FeatureCollection'; features: Feature[] };

export function exteriorRing(g: Geo): number[][] {
  return g.type === 'Polygon' ? (g.coordinates as number[][][])[0] : (g.coordinates as number[][][][])[0][0];
}

export function centroid(g: Geo): [number, number] {
  const ring = exteriorRing(g);
  return [ring.reduce((a, p) => a + p[0], 0) / ring.length, ring.reduce((a, p) => a + p[1], 0) / ring.length];
}

function scaleGeometry(g: Geo, k: number): Geo {
  const [cx, cy] = centroid(g);
  const scale = (ring: number[][]) => ring.map(([x, y]) => [cx + (x - cx) * k, cy + (y - cy) * k]);
  if (g.type === 'Polygon') return { type: 'Polygon', coordinates: (g.coordinates as number[][][]).map(scale) };
  return { type: 'MultiPolygon', coordinates: (g.coordinates as number[][][][]).map((poly) => poly.map(scale)) };
}

// Zwei kleinere Kopien des Kerns ergeben den Verlauf, die Umrisse der möglichen Zonen bekommen eine Beschriftung
export function withExtras(zones: Collection): { zones: Collection; outlines: Collection } {
  const features = [...zones.features];
  const outlines: Feature[] = [];
  for (const f of zones.features) {
    const p = f.properties as { band: string; hours: number };
    if (p.band === 'core') {
      features.push({ ...f, geometry: scaleGeometry(f.geometry, 0.66), properties: { ...p, band: 'core1' } });
      features.push({ ...f, geometry: scaleGeometry(f.geometry, 0.33), properties: { ...p, band: 'core2' } });
    }
    if (p.band === 'possible' && p.hours > 0) {
      outlines.push({ type: 'Feature', geometry: { type: 'LineString', coordinates: exteriorRing(f.geometry) },
        properties: { label: `+${p.hours} h`, hours: p.hours } });
    }
  }
  return { zones: { ...zones, features }, outlines: { type: 'FeatureCollection', features: outlines } };
}
