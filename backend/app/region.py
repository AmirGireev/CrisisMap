# Legt das Gebiet fest und prüft, ob Punkte darin liegen.
import functools
import json
import os

from shapely.geometry import Point, box, mapping, shape
from shapely.prepared import prep

# (west, süd, ost, nord)
BBOX_LAND = (-9.6, 36.9, -6.1, 42.2)
BBOX_SEA = (-13.0, 35.0, -5.5, 43.0)
CENTER = (-8.0, 39.6)  # lon, lat
WORLD = (-180.0, -85.06, 180.0, 85.06)

DATA = os.path.join(os.path.dirname(__file__), '..', 'data')
GEOJSON_PATH = os.path.join(DATA, 'portugal_mainland.geojson')  # grob (Natural Earth)
OSM_PATH = os.path.join(DATA, 'portugal_osm.geojson')  # genau (OpenStreetMap)
SEA_PATH = os.path.join(DATA, 'portugal_sea.geojson')  # offenes Meer, nur für die Karten-Abdeckung
COAST_PATH = os.path.join(DATA, 'portugal_coast.geojson')  # Küstenlinie des offenen Meeres
FAR_PATH = os.path.join(DATA, 'portugal_far_coast.geojson')  # grobe Küsten der Nachbarländer
SEA_AREA = (-10.4, 36.7, -6.1, 42.25)


def bbox_str(b):
    return ','.join(str(x) for x in b)


def _load(path):
    with open(path, encoding='utf-8') as f:
        return shape(json.load(f)['features'][0]['geometry'])


@functools.lru_cache(maxsize=1)
def land_geometry():
    if not has_border_file():
        # Notlösung: Rechteck
        return box(*BBOX_LAND)
    rough = _load(GEOJSON_PATH).intersection(box(*BBOX_LAND))
    if os.path.exists(OSM_PATH):
        # Genaue OSM-Grenze, aber ohne das Küstenmeer, das sie mit enthält
        return _load(OSM_PATH).intersection(box(*BBOX_LAND)).intersection(rough.buffer(0.03))
    return rough


@functools.lru_cache(maxsize=1)
def land():
    # Küstentoleranz ca. 2 km
    return prep(land_geometry().buffer(0.02))


def has_border_file():
    return os.path.exists(GEOJSON_PATH)


def in_land(lat, lon):
    return land().contains(Point(lon, lat))


def in_sea_box(lat, lon):
    w, s, e, n = BBOX_SEA
    return w <= lon <= e and s <= lat <= n


def map_hole():
    # Portugal mit Flussmündungen und Lagunen, nur das offene Meer bleibt draußen (falls die Meeres-Datei da ist)
    if os.path.exists(SEA_PATH) and os.path.exists(OSM_PATH):
        return _load(OSM_PATH).intersection(box(*SEA_AREA)).difference(_load(SEA_PATH).buffer(0))
    return land_geometry()


@functools.lru_cache(maxsize=1)
def mask_geojson():
    # Ganze Welt mit einem Loch in Form Portugals (ca. 10 m Toleranz)
    hole = map_hole().buffer(0.0001).simplify(0.0001)
    return {'type': 'Feature', 'properties': {},
            'geometry': mapping(box(*WORLD).difference(hole))}


def coast_features():
    # Küstenlinie in Portugal (own=1) und die blasse Küste der Nachbarländer (own=0)
    if not (os.path.exists(COAST_PATH) and os.path.exists(OSM_PATH) and os.path.exists(FAR_PATH)):
        return []
    lines = _load(COAST_PATH)
    own_area = _load(OSM_PATH).intersection(box(*SEA_AREA)).buffer(0.003)
    detail = box(*SEA_AREA).buffer(0.05)
    far = _load(FAR_PATH).difference(detail).union(lines.difference(own_area))
    parts = ((1, lines.intersection(own_area)), (0, far))
    return [{'type': 'Feature', 'properties': {'own': own}, 'geometry': mapping(g)} for own, g in parts if not g.is_empty]


@functools.lru_cache(maxsize=1)
def area_geojson():
    # Portugal selbst, damit die Karte nur dortige Namen anzeigt
    area = land_geometry().buffer(0.002).simplify(0.002)
    return {'type': 'Feature', 'properties': {}, 'geometry': mapping(area)}
