# Legt das Gebiet fest und prüft, ob Punkte darin liegen.
import functools
import json
import os

from shapely.geometry import Point, box, shape
from shapely.prepared import prep

# (west, süd, ost, nord)
BBOX_LAND = (-9.6, 36.9, -6.1, 42.2)
BBOX_SEA = (-13.0, 35.0, -5.5, 43.0)
CENTER = (-8.0, 39.6)  # lon, lat

GEOJSON_PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'portugal_mainland.geojson')


def bbox_str(b):
    return ','.join(str(x) for x in b)


@functools.lru_cache(maxsize=1)
def land():
    if os.path.exists(GEOJSON_PATH):
        with open(GEOJSON_PATH, encoding='utf-8') as f:
            g = shape(json.load(f)['features'][0]['geometry'])
        # Küstentoleranz ca. 2 km
        g = g.intersection(box(*BBOX_LAND)).buffer(0.02)
    else:
        # Notlösung: Rechteck
        g = box(*BBOX_LAND)
    return prep(g)


def has_border_file():
    return os.path.exists(GEOJSON_PATH)


def in_land(lat, lon):
    return land().contains(Point(lon, lat))


def in_sea_box(lat, lon):
    w, s, e, n = BBOX_SEA
    return w <= lon <= e and s <= lat <= n
