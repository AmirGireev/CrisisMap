// Lädt die Liberty-Karte von OpenFreeMap und färbt sie kontrastreich ("Vivid") um, die Formen bleiben gleich.
import type { StyleSpecification } from 'maplibre-gl';

export const STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty';

type Layer = { id: string; type: string; 'source-layer'?: string; layout?: Record<string, unknown>;
  paint?: Record<string, unknown> };
type Road = 'motorway' | 'trunk' | 'sec' | 'minor' | 'link';

const T = {
  bg: '#fdfdfb', water: '#2f9bff', waterway: '#2f9bff', wood: '#5fcf6a', grass: '#9ce08a', park: '#7fd882',
  parkLine: '#5fc06a', sand: '#fbe9a8', res: '#f1efe9', soft: '#f1efe9', building: '#e4e1d8', boundary: '#8a8a8a',
  label: '#1a1a1a', halo: '#ffffff', rail: '#b0b0b0',
  fill: { motorway: '#ff7a45', trunk: '#ffa94d', sec: '#ffd966', minor: '#ffffff', link: '#ffd966' },
  casing: { motorway: '#b5502b', trunk: '#b77a2a', sec: '#b59a3a', minor: '#a8a8a8', link: '#b77a2a' },
};

const ROAD_WIDTH = 0.8;

function roadKind(id: string): Road | null {
  if (/motorway/.test(id)) return 'motorway';
  if (/^(road|bridge|tunnel)_link/.test(id)) return 'link';
  if (/trunk_primary/.test(id)) return 'trunk';
  if (/secondary_tertiary/.test(id)) return 'sec';
  if (/street|minor|service_track/.test(id)) return 'minor';
  return null;
}

function recolor(layers: Layer[]) {
  for (const l of layers) {
    const id = l.id;
    const paint = (l.paint ??= {});
    if (id === 'background') paint['background-color'] = T.bg;
    else if (id === 'natural_earth' || id === 'building-3d') l.layout = { ...l.layout, visibility: 'none' };
    else if (id === 'park') paint['fill-color'] = T.park;
    else if (id === 'park_outline') paint['line-color'] = T.parkLine;
    else if (id === 'landuse_residential') paint['fill-color'] = T.res;
    else if (id === 'landcover_wood') { paint['fill-color'] = T.wood; paint['fill-opacity'] = 0.9; }
    else if (id === 'landcover_grass') paint['fill-color'] = T.grass;
    else if (id === 'landcover_sand' || id === 'landcover_ice') paint['fill-color'] = T.sand;
    else if (/^landuse_(pitch|track)$/.test(id)) paint['fill-color'] = T.grass;
    else if (/^landuse_(cemetery|hospital|school)$/.test(id) || id === 'aeroway_fill') paint['fill-color'] = T.soft;
    else if (id === 'water') paint['fill-color'] = T.water;
    else if (/^waterway/.test(id) && l.type === 'line') paint['line-color'] = T.waterway;
    else if (id === 'building') paint['fill-color'] = T.building;
    else if (/^boundary/.test(id) && l.type === 'line') paint['line-color'] = T.boundary;
    else if (l.type === 'line' && /rail/.test(id)) paint['line-color'] = T.rail;
    else if (l.type === 'line' && l['source-layer'] === 'transportation'
      && /^(road|bridge|tunnel)_/.test(id) && !/path|pedestrian|rail/.test(id)) {
      const k = roadKind(id);
      if (!k) continue;
      paint['line-color'] = /_casing/.test(id) ? T.casing[k] : T.fill[k];
      paint['line-opacity'] = 1;
      // Hauptstraßen etwas schmaler als im Original, damit sie nicht dominieren, Nebenstraßen bleiben
      const w = paint['line-width'];
      if (k !== 'minor' && Array.isArray(w) && w[0] === 'interpolate') {
        paint['line-width'] = w.map((x, i) => (i >= 4 && i % 2 === 0 && typeof x === 'number' ? x * ROAD_WIDTH : x));
      }
    } else if (l.type === 'symbol' && l.layout?.['text-field']) {
      paint['text-color'] = T.label;
      paint['text-halo-color'] = T.halo;
    }
  }
}

// Bei einem Fehler gilt die normale Liberty-Karte
export async function loadMapStyle(): Promise<StyleSpecification | string> {
  try {
    const res = await fetch(STYLE_URL);
    if (!res.ok) throw new Error(String(res.status));
    const style = await res.json();
    recolor(style.layers as Layer[]);
    return style as StyleSpecification;
  } catch {
    return STYLE_URL;
  }
}
