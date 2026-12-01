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


def bbox_str(b):
    return ','.join(str(x) for x in b)


def _load(path):
    with open(path, encoding='utf-8') as f:
        return shape(json.load(f)['features'][0]['geometry'])


@functools.lru_cache(maxsize=1)
def _raw_land():
    if not os.path.exists(GEOJSON_PATH):
        # Notlösung: Rechteck
        return box(*BBOX_LAND)
    rough = _load(GEOJSON_PATH).intersection(box(*BBOX_LAND))
    if os.path.exists(OSM_PATH):
        # Genaue OSM-Grenze, aber ohne das Küstenmeer, das sie mit enthält
        return _load(OSM_PATH).intersection(box(*BBOX_LAND)).intersection(rough.buffer(0.03))
    return rough


def land_geometry():
    return _raw_land()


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


@functools.lru_cache(maxsize=1)
def mask_geojson():
    # Ganze Welt mit einem Loch in Form Portugals (ca. 30 m Toleranz)
    hole = _raw_land().buffer(0.0003).simplify(0.0001)
    return {'type': 'Feature', 'properties': {},
            'geometry': mapping(box(*WORLD).difference(hole))}


@functools.lru_cache(maxsize=1)
def area_geojson():
    # Portugal selbst, damit die Karte nur dortige Namen anzeigt
    area = _raw_land().buffer(0.002).simplify(0.002)
    return {'type': 'Feature', 'properties': {}, 'geometry': mapping(area)}
