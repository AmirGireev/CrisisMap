// Lädt die Liberty-Karte von OpenFreeMap und färbt sie kontrastreich ("Poster") um, die Formen bleiben gleich.
import type { StyleSpecification } from 'maplibre-gl';

const STYLE_URL = 'https://tiles.openfreemap.org/styles/liberty';

// Das offene Meer und alles außerhalb Portugals liegt unter einer dunkleren Abdeckung, Wasser in Portugal bleibt hell
export const OUTSIDE_WATER = '#0d5aa7';

// Linie rund um Portugal: Küste und Landgrenze
const OUTLINE = '#1c2b33';
// Umrisse anderer Länder: helle, schwache Linien auf der dunklen Abdeckung
const FAR_LINE = '#a9cdf5';
const IS_PORTUGAL = ['any', ['==', ['get', 'adm0_l'], 'PRT'], ['==', ['get', 'adm0_r'], 'PRT']];
// Ein Teil der Grenze zu Spanien ist in den Kartendaten als umstritten markiert und trägt nur den Namen
const IS_PT_DISPUTED = ['in', 'Portugal', ['coalesce', ['get', 'disputed_name'], '']];

type Layer = { id: string; type: string; source?: string; 'source-layer'?: string; filter?: unknown;
  layout?: Record<string, unknown>; paint?: Record<string, unknown> };
type Road = 'motorway' | 'trunk' | 'sec' | 'minor' | 'link';

const T = {
  bg: '#ffffff', water: '#2196f3', waterway: '#2196f3', wood: '#43a047', grass: '#a5d6a7', park: '#66bb6a',
  parkLine: '#2e7d32', sand: '#fff3a0', res: '#d7dbe0', soft: '#eceff1', building: '#bfc5cc', boundary: '#455a64',
  label: '#0b0f12', halo: '#ffffff', rail: '#78909c',
  fill: { motorway: '#ffb300', trunk: '#ffd54f', sec: '#ffffff', minor: '#ffffff', link: '#ffd54f' },
  casing: { motorway: '#212529', trunk: '#343a40', sec: '#495057', minor: '#868e96', link: '#343a40' },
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
    else if (id === 'boundary_2') {
      // Grenzen anderer Länder sind kaum zu sehen, die Linie um Portugal kommt als eigene Ebene dazu
      l.filter = ['all', l.filter, ['!', IS_PORTUGAL]];
      paint['line-color'] = FAR_LINE;
      paint['line-opacity'] = 0.4;
    } else if (id === 'boundary_disputed') {
      l.filter = ['all', l.filter, ['!', IS_PT_DISPUTED]];
      paint['line-color'] = FAR_LINE;
      paint['line-opacity'] = 0.4;
    } else if (/^boundary/.test(id) && l.type === 'line') {
      paint['line-color'] = T.boundary;
      paint['line-opacity'] = 0.22;
    }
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

// Küstenlinie (unter der Abdeckung, so nur in Portugal sichtbar), Landgrenze und blasse Küsten der Nachbarländer (über der Abdeckung)
function addOutline(layers: Layer[]) {
  const width = ['interpolate', ['linear'], ['zoom'], 3, 1.5, 8, 2.2, 12, 3];
  const coast: Layer = { id: 'coast', type: 'line', source: 'openmaptiles', 'source-layer': 'water',
    filter: ['==', ['get', 'class'], 'ocean'], layout: { 'line-cap': 'round', 'line-join': 'round' },
    paint: { 'line-color': OUTLINE, 'line-width': width } };
  const border = layers.find((l) => l.id === 'boundary_2');
  const firstSymbol = layers.findIndex((l) => l.type === 'symbol');
  if (!border || firstSymbol < 0) return;
  const own: Layer = { ...border, id: 'boundary_pt', filter: ['all', ['==', ['get', 'admin_level'], 2],
    ['!=', ['get', 'maritime'], 1], ['any', IS_PORTUGAL, IS_PT_DISPUTED]],
  paint: { 'line-color': OUTLINE, 'line-width': width } };
  const far: Layer = { ...coast, id: 'coast_far', paint: { 'line-color': FAR_LINE, 'line-opacity': 0.4, 'line-width': 1 } };
  layers.splice(layers.indexOf(border) + 1, 0, own, far);
  layers.splice(firstSymbol, 0, coast);
}

// Bei einem Fehler gilt die normale Liberty-Karte
export async function loadMapStyle(): Promise<StyleSpecification | string> {
  try {
    const res = await fetch(STYLE_URL);
    if (!res.ok) throw new Error(String(res.status));
    const style = await res.json();
    recolor(style.layers as Layer[]);
    addOutline(style.layers as Layer[]);
    return style as StyleSpecification;
  } catch {
    return STYLE_URL;
  }
}
