# Legt das Gebiet fest (Festland-Portugal plus Atlantik vor der Küste). Alle
# anderen Module fragen hier, ob ein Punkt im Land oder im erlaubten Meeresgebiet liegt.
import functools
import json
import os

from shapely.geometry import Point, box, shape
from shapely.prepared import prep

# (west, süd, ost, nord) in Grad
BBOX_LAND = (-9.6, 36.9, -6.1, 42.2)    # Festland-Portugal (Rechteck)
BBOX_SEA = (-13.0, 35.0, -5.5, 43.0)    # Land + Atlantik vor der Küste (Gloria-Verwerfung)
CENTER = (-8.0, 39.6)                   # Kartenmitte (lon, lat)

GEOJSON_PATH = os.path.join(os.path.dirname(__file__), '..', 'data', 'portugal_mainland.geojson')


def bbox_str(b):
    # Rechteck als Text "west,süd,ost,nord" für Web-Abfragen
    return ','.join(str(x) for x in b)


@functools.lru_cache(maxsize=1)
def land():
    # Landesgrenze (einmal geladen und gemerkt)
    if os.path.exists(GEOJSON_PATH):
        with open(GEOJSON_PATH, encoding='utf-8') as f:
            g = shape(json.load(f)['features'][0]['geometry'])
        # Azoren/Madeira abschneiden, kleine Küstentoleranz (ca. 2 km)
        g = g.intersection(box(*BBOX_LAND)).buffer(0.02)
    else:
        # Notlösung: Rechteck, enthält auch Teile Spaniens!
        g = box(*BBOX_LAND)
    return prep(g)


def has_border_file():
    # Gibt es die echte Landesgrenze? (sonst gilt nur das grobe Rechteck)
    return os.path.exists(GEOJSON_PATH)


def in_land(lat, lon):
    # Liegt der Punkt auf dem Festland?
    return land().contains(Point(lon, lat))


def in_sea_box(lat, lon):
    # Liegt der Punkt im Rechteck aus Land + Küstenmeer?
    w, s, e, n = BBOX_SEA
    return w <= lon <= e and s <= lat <= n
