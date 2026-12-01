# Sucht für einen Brandherd das nächste Schutzgebiet, das nicht bedroht ist und vom Feuer wegliegt.
import functools
import json
import math
import os

from shapely.geometry import shape

FILE = os.environ.get('NATURA_FILE') or os.path.join(
    os.path.dirname(__file__), '..', '..', 'data', 'natura2000_pt.geojson')


def has_file():
    return os.path.exists(FILE)


@functools.lru_cache(maxsize=1)
def load_areas():
    with open(FILE, encoding='utf-8') as f:
        feats = json.load(f)['features']
    out = []
    for ft in feats:
        try:
            geom = shape(ft['geometry'])
            p = ft['properties']
            out.append({'code': str(p['SITECODE']), 'name': str(p.get('SITENAME') or p['SITECODE']),
                        'geom': geom})
        except (KeyError, ValueError, TypeError):
            continue
    return out


def km_between(a, b):
    (lo1, la1), (lo2, la2) = a, b
    p1, p2, dl = math.radians(la1), math.radians(la2), math.radians(lo2 - lo1)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def bearing(a, b):
    (lo1, la1), (lo2, la2) = a, b
    p1, p2, dl = math.radians(la1), math.radians(la2), math.radians(lo2 - lo1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360


def angle_diff(x, y):
    d = abs(x - y) % 360
    return min(d, 360 - d)


def nearest_refuge(origin, spread_bearing, danger, areas):
    # origin = (lon, lat) des Brandherds, danger = größte mögliche Zone
    best = None
    for a in areas:
        if a['geom'].intersects(danger):
            continue  # ebenfalls bedroht
        c = a['geom'].centroid
        pt = (c.x, c.y)
        if angle_diff(bearing(origin, pt), spread_bearing) < 90:
            continue  # läge in Zugrichtung des Feuers
        d = km_between(origin, pt)
        if best is None or d < best['distance_km']:
            best = {'code': a['code'], 'name': a['name'], 'distance_km': round(d, 1),
                    'bearing_deg': round(bearing(origin, pt)),
                    'line': {'type': 'LineString', 'coordinates': [list(origin), list(pt)]},
                    'estimate': True}
    return best
