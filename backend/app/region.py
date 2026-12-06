# Legt das Gebiet fest und prüft, ob Punkte darin liegen.
import functools
import json
import os

from shapely.geometry import Point, box, mapping, shape
from shapely.prepared import prep

# Gebiets-Rahmen
BBOX_LAND = (-9.6, 36.9, -6.1, 42.2)
BBOX_SEA = (-13.0, 35.0, -5.5, 43.0)
WORLD = (-180.0, -85.06, 180.0, 85.06)

DATA = os.path.join(os.path.dirname(__file__), '..', 'data')
GEOJSON_PATH = os.path.join(DATA, 'portugal_mainland.geojson')
OSM_PATH = os.path.join(DATA, 'portugal_osm.geojson')
SEA_PATH = os.path.join(DATA, 'portugal_sea.geojson')
COAST_PATH = os.path.join(DATA, 'portugal_coast.geojson')
FAR_PATH = os.path.join(DATA, 'portugal_far_coast.geojson')
SEA_AREA = (-10.4, 36.7, -6.1, 42.25)


def bbox_str(b):
    return ','.join(str(x) for x in b)


def _load(path):
    with open(path, encoding='utf-8') as f:
        return shape(json.load(f)['features'][0]['geometry'])


@functools.lru_cache(maxsize=1)
# Landfläche
def land_geometry():
    if not has_border_file():
        # Ersatz-Rechteck
        return box(*BBOX_LAND)
    rough = _load(GEOJSON_PATH).intersection(box(*BBOX_LAND))
    if os.path.exists(OSM_PATH):
        # Küstenmeer abschneiden
        return _load(OSM_PATH).intersection(box(*BBOX_LAND)).intersection(rough.buffer(0.03))
    return rough


@functools.lru_cache(maxsize=1)
def land():
    return prep(land_geometry().buffer(0.02))


def has_border_file():
    return os.path.exists(GEOJSON_PATH)


def in_land(lat, lon):
    return land().contains(Point(lon, lat))


# Meer inklusive
def in_sea_box(lat, lon):
    w, s, e, n = BBOX_SEA
    return w <= lon <= e and s <= lat <= n


def map_hole():
    if os.path.exists(SEA_PATH) and os.path.exists(OSM_PATH):
        return _load(OSM_PATH).intersection(box(*SEA_AREA)).difference(_load(SEA_PATH).buffer(0))
    return land_geometry()


@functools.lru_cache(maxsize=1)
# Weltmaske
def mask_geojson():
    hole = map_hole().buffer(0.0001).simplify(0.0001)
    return {'type': 'Feature', 'properties': {},
            'geometry': mapping(box(*WORLD).difference(hole))}


# Küstenlinien
def coast_features():
    if not (os.path.exists(COAST_PATH) and os.path.exists(OSM_PATH) and os.path.exists(FAR_PATH)):
        return []
    lines = _load(COAST_PATH)
    own_area = _load(OSM_PATH).intersection(box(*SEA_AREA)).buffer(0.003)
    far = _load(FAR_PATH).difference(_load(OSM_PATH).intersection(box(*SEA_AREA)))
    parts = ((1, lines.intersection(own_area)), (0, far))
    return [{'type': 'Feature', 'properties': {'own': own}, 'geometry': mapping(g)} for own, g in parts if not g.is_empty]


@functools.lru_cache(maxsize=1)
def area_geojson():
    area = land_geometry().buffer(0.002).simplify(0.002)
    return {'type': 'Feature', 'properties': {}, 'geometry': mapping(area)}
