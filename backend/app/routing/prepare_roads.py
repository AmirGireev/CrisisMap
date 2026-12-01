# Einmaliges Skript: macht aus der OSM-Datei von Portugal kleine Straßendateien und die Ortsliste.
import json
import math
import os
import sys
import time
from array import array

import numpy as np

from app.region import in_land
from app.routing import graph, places

MAIN = {'motorway', 'motorway_link', 'trunk', 'trunk_link', 'primary', 'primary_link',
        'secondary', 'secondary_link', 'tertiary', 'tertiary_link'}
SMALL = {'unclassified', 'residential', 'living_street'}
PLACES = {'city', 'town', 'village', 'hamlet'}
NEAR_PLACE_KM = 2
# Standard-Tempo in km/h, wenn kein Tempolimit eingetragen ist
SPEED = {'motorway': 100, 'trunk': 90, 'primary': 70, 'secondary': 60, 'tertiary': 50,
         'unclassified': 40, 'residential': 30, 'living_street': 10}


def speed_kmh(tags):
    base = tags.get('highway', '').replace('_link', '')
    raw = str(tags.get('maxspeed', '')).strip().lower()
    try:
        v = float(raw.split()[0])
        if 'mph' in raw:
            v *= 1.609
        if 5 <= v <= 140:
            return v
    except (ValueError, IndexError):
        pass
    return SPEED.get(base, 30)


def direction(tags):
    # 1 = nur vorwärts, -1 = nur rückwärts, 0 = beide Richtungen
    o = str(tags.get('oneway', '')).lower()
    if o in ('yes', 'true', '1'):
        return 1
    if o == '-1':
        return -1
    if o == 'no':
        return 0
    if tags.get('junction') == 'roundabout' or tags.get('highway') in ('motorway', 'motorway_link'):
        return 1
    return 0


def meters(a, b):
    return graph.km_between(a[0], a[1], b[0], b[1]) * 1000


def usable(tags):
    # Private Wege und Wege ohne Auto-Zugang fallen weg
    return tags.get('access') not in ('private', 'no') and tags.get('motor_vehicle') not in ('no', 'private')


class Edges:
    # Sammelt gerichtete Kanten (von, nach, Sekunden) platzsparend, bis sie als Kachel gespeichert werden
    def __init__(self):
        self.uid, self.vid = array('q'), array('q')
        self.t, self.xy = array('f'), array('f')

    def add(self, a_id, a, b_id, b, sec):
        self.uid.append(a_id)
        self.vid.append(b_id)
        self.t.append(sec)
        self.xy.extend((a[0], a[1], b[0], b[1]))

    def arrays(self):
        m = len(self.uid)
        if m == 0:
            return {'nid': np.zeros(0, np.int64), 'xy': np.zeros((0, 2), np.float32),
                    'u': np.zeros(0, np.int32), 'v': np.zeros(0, np.int32), 't': np.zeros(0, np.float32)}
        ids = np.concatenate([np.frombuffer(self.uid, np.int64), np.frombuffer(self.vid, np.int64)])
        xy = np.frombuffer(self.xy, np.float32).reshape(m, 4)
        pts = np.concatenate([xy[:, :2], xy[:, 2:]])
        uniq, first, inv = np.unique(ids, return_index=True, return_inverse=True)
        return {'nid': uniq, 'xy': pts[first], 'u': inv[:m].astype(np.int32),
                'v': inv[m:].astype(np.int32), 't': np.frombuffer(self.t, np.float32).copy()}


def add_way(ids, pts, tags, edges_for):
    # Eine OSM-Straße wird zu Kanten, jede Kante gehört zur Kachel ihres Startpunkts
    ms = speed_kmh(tags) / 3.6
    d = direction(tags)
    for k in range(len(ids) - 1):
        a, b = pts[k], pts[k + 1]
        sec = meters(a, b) / ms
        if d >= 0 and (e := edges_for(a)) is not None:
            e.add(ids[k], a, ids[k + 1], b, sec)
        if d <= 0 and (e := edges_for(b)) is not None:
            e.add(ids[k + 1], b, ids[k], a, sec)


def build_arrays(elements):
    # Aus einfachen Weg-Beschreibungen (nodes, geometry, tags) Kanten bauen, kaputte werden übersprungen
    edges = Edges()
    for el in elements:
        try:
            if el.get('type') != 'way':
                continue
            ids, geo = el['nodes'], el['geometry']
            if len(ids) != len(geo) or len(ids) < 2:
                continue
            pts = [(float(g['lon']), float(g['lat'])) for g in geo]
            add_way([int(i) for i in ids], pts, el.get('tags', {}), lambda p: edges)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return edges.arrays()


def save_tile(t, arrays):
    os.makedirs(graph.ROADS_DIR, exist_ok=True)
    path = graph.tile_path(t)
    tmp = path[:-len('.npz')] + '.tmp.npz'
    np.savez_compressed(tmp, **arrays)
    os.replace(tmp, path)


def tile_of(p):
    return (math.floor(p[0] / graph.TILE), math.floor(p[1] / graph.TILE))


def read_places(pbf):
    import osmium
    out = []
    for n in osmium.FileProcessor(pbf, osmium.osm.NODE).with_filter(osmium.filter.KeyFilter('place')):
        if n.tags.get('place') in PLACES and n.location.valid() and in_land(n.location.lat, n.location.lon):
            out.append({'name': str(n.tags.get('name', '?'))[:100], 'lon': n.location.lon, 'lat': n.location.lat})
    return out


def read_roads(pbf, found):
    # Hauptstraßen immer, kleine Straßen nur nahe Orten (ca. 2 km)
    import osmium
    from scipy.spatial import cKDTree
    cos = math.cos(math.radians(39.5))
    tree = cKDTree(np.array([[p['lon'] * cos, p['lat']] for p in found])) if found else None
    reach = NEAR_PLACE_KM / 111.2
    land = graph.land_tiles()
    buckets = {}

    def edges_for(p):
        t = tile_of(p)
        if t not in land:
            return None
        return buckets.setdefault(t, Edges())

    ways = (osmium.FileProcessor(pbf, osmium.osm.NODE | osmium.osm.WAY).with_locations()
            .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
            .with_filter(osmium.filter.KeyFilter('highway')))
    count = 0
    for w in ways:
        hw = w.tags.get('highway')
        if hw not in MAIN and hw not in SMALL:
            continue
        tags = {k: w.tags.get(k) for k in ('highway', 'maxspeed', 'oneway', 'junction', 'access',
                                            'motor_vehicle') if w.tags.get(k) is not None}
        if not usable(tags):
            continue
        try:
            ids = [n.ref for n in w.nodes]
            pts = [(n.lon, n.lat) for n in w.nodes]
        except osmium.InvalidLocationError:
            continue
        if len(ids) < 2:
            continue
        if hw in SMALL:
            if tree is None:
                continue
            dist, _ = tree.query(np.array(pts) * np.array([cos, 1.0]))
            if dist.min() > reach:
                continue
        add_way(ids, pts, tags, edges_for)
        count += 1
        if count % 200000 == 0:
            print(f'  {count} Straßen gelesen', flush=True)
    return buckets


def run(pbf):
    start = time.time()
    print('Lese Orte ...', flush=True)
    found = read_places(pbf)
    os.makedirs(os.path.dirname(places.PLACES_FILE), exist_ok=True)
    with open(places.PLACES_FILE, 'w', encoding='utf-8') as f:
        json.dump(found, f, ensure_ascii=False)
    print(f'Orte gespeichert: {len(found)} ({time.time() - start:.0f} s)', flush=True)
    print('Lese Straßen ...', flush=True)
    buckets = read_roads(pbf, found)
    total = 0
    for t in sorted(graph.land_tiles()):
        arrays = (buckets.pop(t, None) or Edges()).arrays()
        save_tile(t, arrays)
        total += len(arrays['u'])
    print(f'Fertig: {len(graph.land_tiles())} Kacheln, {total} Straßenstücke, {time.time() - start:.0f} s',
          flush=True)
    return total


if __name__ == '__main__':
    if len(sys.argv) != 2 or not os.path.exists(sys.argv[1]):
        print('Aufruf: .venv\\Scripts\\python.exe -m app.routing.prepare_roads <Datei.osm.pbf>')
        sys.exit(1)
    sys.exit(0 if run(sys.argv[1]) else 1)
