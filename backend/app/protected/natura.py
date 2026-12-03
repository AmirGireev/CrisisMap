# Liest die Natura-2000-Datei einmal und prüft, ob eine mögliche Feuerzone ein Schutzgebiet berühren kann.
import functools
import json
import math
import os

from shapely import STRtree
from shapely.geometry import Point, mapping, shape
from shapely.ops import nearest_points

from app.schema import ProtectedAlert

FILE = os.environ.get('NATURA_FILE') or os.path.join(
    os.path.dirname(__file__), '..', '..', 'data', 'natura2000_pt.geojson')


def has_file():
    return os.path.exists(FILE)


@functools.lru_cache(maxsize=1)
def load():
    # Datei einmal prüfen und im Speicher halten, kaputte Einträge werden übersprungen
    with open(FILE, encoding='utf-8') as f:
        feats = json.load(f)['features']
    areas = []
    for ft in feats:
        try:
            p = ft['properties']
            geom = shape(ft['geometry'])
            if not geom.is_valid:
                geom = geom.buffer(0)
            code = str(p['SITECODE'])[:40]
            if geom.is_empty or not code.startswith('PT'):
                continue
            areas.append({'code': code, 'name': str(p.get('SITENAME') or code)[:200],
                          'type': str(p.get('SITETYPE') or '')[:10], 'geom': geom})
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    tree = STRtree([a['geom'] for a in areas])
    geojson = {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'geometry': mapping(a['geom']),
         'properties': {'code': a['code'], 'name': a['name'], 'type': a['type']}} for a in areas]}
    return areas, tree, geojson


def geojson():
    return load()[2]


def at(lat, lon, near_km=10):
    # Gebiete, in denen der Punkt liegt, und sonst das nächste Gebiet in der Nähe
    if not has_file():
        return None
    areas, tree, _ = load()
    p = Point(lon, lat)
    inside = [areas[i] for i in tree.query(p, predicate='intersects')]
    if inside:
        return {'inside': [{'name': a['name'], 'code': a['code']} for a in inside], 'nearest': None}
    best = None
    for i in tree.query(p.buffer(near_km / 90)):
        a = areas[i]
        q = nearest_points(a['geom'], p)[0]
        km = 111.2 * math.hypot((q.x - lon) * math.cos(math.radians(lat)), q.y - lat)
        if km <= near_km and (best is None or km < best['km']):
            best = {'name': a['name'], 'code': a['code'], 'km': round(km, 1)}
    return {'inside': [], 'nearest': best}


def center(code):
    # Ein Punkt mitten im Gebiet (Breite, Länge), None wenn es das Gebiet nicht gibt
    if not has_file():
        return None
    for a in load()[0]:
        if a['code'] == code:
            p = a['geom'].representative_point()
            return p.y, p.x
    return None


def alerts(forecast):
    # Pro Brandherd und Gebiet nur der früheste Zeitpunkt, an dem die mögliche Zone das Gebiet berührt
    if not has_file():
        return []
    areas, tree, _ = load()
    first = {}
    for z in forecast:
        for i in tree.query(z['poly'], predicate='intersects'):
            key = (z['cluster'], i)
            if key not in first or z['hours'] < first[key]:
                first[key] = z['hours']
    out = [ProtectedAlert(cluster=c, area_code=areas[i]['code'], area_name=areas[i]['name'],
                          hours=h).model_dump()
           for (c, i), h in first.items()]
    return sorted(out, key=lambda a: (a['hours'], a['area_name']))
