# Legt das Gebiet fest und prüft, ob Punkte darin liegen.
import functools
import json
import os

from shapely.geometry import LineString, Point, Polygon, box, mapping, shape
from shapely.ops import unary_union
from shapely.prepared import prep

# (west, süd, ost, nord)
BBOX_LAND = (-9.6, 36.9, -6.1, 42.2)
BBOX_SEA = (-13.0, 35.0, -5.5, 43.0)
CENTER = (-8.0, 39.6)  # lon, lat
MASK_BOX = (-30.0, 25.0, 10.0, 55.0)
GUADIANA_LON = -7.41  # Grenzfluss zu Spanien im Süden

GEOJSON_PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'portugal_mainland.geojson')


def bbox_str(b):
    return ','.join(str(x) for x in b)


@functools.lru_cache(maxsize=1)
def _raw_land():
    if os.path.exists(GEOJSON_PATH):
        with open(GEOJSON_PATH, encoding='utf-8') as f:
            g = shape(json.load(f)['features'][0]['geometry'])
        return g.intersection(box(*BBOX_LAND))
    # Notlösung: Rechteck
    return box(*BBOX_LAND)


@functools.lru_cache(maxsize=1)
def land():
    # Küstentoleranz ca. 2 km
    return prep(_raw_land().buffer(0.02))


def has_border_file():
    return os.path.exists(GEOJSON_PATH)


def in_land(lat, lon):
    return land().contains(Point(lon, lat))


def in_sea_box(lat, lon):
    w, s, e, n = BBOX_SEA
    return w <= lon <= e and s <= lat <= n


def _frange(a, b, step=0.05):
    x = a
    while x <= b:
        yield x
        x += step


def _sea_shadows(g):
    # Meer westlich und südlich der Küste, ohne Spanien
    w, s = BBOX_SEA[0], BBOX_SEA[1]
    gw, gs, ge, gn = g.bounds
    west = []
    for lat in _frange(gs, gn):
        hit = g.intersection(LineString([(w, lat), (ge, lat)]))
        if not hit.is_empty:
            west.append((hit.bounds[0], lat))
    south = []
    for lon in _frange(gw, GUADIANA_LON):
        hit = g.intersection(LineString([(lon, s), (lon, gn)]))
        if not hit.is_empty:
            south.append((lon, hit.bounds[1]))
    shapes = []
    if len(west) > 1:
        shapes.append(Polygon([(w, west[0][1])] + west + [(w, west[-1][1])]))
    if len(south) > 1:
        # Bis zum westlichen Rand verlängern, sonst fehlt das Meer im Südwesten
        shapes.append(Polygon([(w, s), (w, south[0][1])] + south + [(south[-1][0], s)]))
    return unary_union(shapes).buffer(0.03) if shapes else Polygon()


@functools.lru_cache(maxsize=1)
def visible_area():
    # Festland plus Küstenmeer, alles andere (Spanien) wird auf der Karte grau
    g = _raw_land()
    u = unary_union([g.buffer(0.01), _sea_shadows(g)])
    # Schmale Buchten (Tejo, Sado) schließen und Löcher füllen
    u = u.buffer(0.1).buffer(-0.1)
    parts = u.geoms if hasattr(u, 'geoms') else [u]
    return unary_union([Polygon(p.exterior) for p in parts]).simplify(0.005)


@functools.lru_cache(maxsize=1)
def mask_geojson():
    # Große Fläche mit Loch in Form des Gebiets
    outer = box(*MASK_BOX)
    return {'type': 'Feature', 'properties': {},
            'geometry': mapping(outer.difference(visible_area()))}
