# Lädt Straßen-Kacheln von OpenStreetMap und berechnet Fluchtrouten, die dem Feuer zuvorkommen.
import functools
import math
import os
import threading

import networkx as nx
import numpy as np
import shapely
from shapely.geometry import Point

from app.region import BBOX_LAND

CACHE_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'graphs')
TILE = 0.25  # Grad, feste kleine Kacheln: schnelle Downloads, wiederverwendbar
OVERLAP = 0.01  # Kacheln überlappen, damit Straßen an den Rändern verbunden bleiben
PAD = 0.15  # Puffer um die Zonen (ca. 15 km)
# Overpass-Server, ohne Angabe der offizielle (bei Überlastung z. B. https://overpass.private.coffee/api)
OVERPASS = os.environ.get('OVERPASS_URL') or 'https://overpass-api.de/api'
MAX_SNAP_KM = 3  # weiter als das von der nächsten Straße = keine Route
CUTOFF = 4 * 3600  # Fahrzeit-Grenze der Suche in Sekunden

_lock = threading.Lock()
_queue = []
_worker = None
_errors = {}


# Kacheln
def tiles_for(bounds):
    w, s, e, n = bounds
    bw, bs, be, bn = BBOX_LAND
    w, s, e, n = max(w - PAD, bw), max(s - PAD, bs), min(e + PAD, be), min(n + PAD, bn)
    if w >= e or s >= n:
        return []
    return [(ix, iy)
            for ix in range(math.floor(w / TILE), math.floor((e - 1e-9) / TILE) + 1)
            for iy in range(math.floor(s / TILE), math.floor((n - 1e-9) / TILE) + 1)]


def tile_bbox(t):
    ix, iy = t
    return (ix * TILE - OVERLAP, iy * TILE - OVERLAP, (ix + 1) * TILE + OVERLAP,
            (iy + 1) * TILE + OVERLAP)


def tile_path(t):
    return os.path.join(CACHE_DIR, f'tile_{t[0]}_{t[1]}.graphml')


def _empty_path(t):
    return tile_path(t)[:-len('.graphml')] + '.empty'


def tile_ready(t):
    return os.path.exists(tile_path(t)) or os.path.exists(_empty_path(t))


def _build_tile(t):
    import osmnx as ox
    from osmnx._errors import InsufficientResponseError
    os.makedirs(CACHE_DIR, exist_ok=True)
    ox.settings.cache_folder = os.path.join(CACHE_DIR, '_cache')
    ox.settings.log_console = False
    ox.settings.overpass_url = OVERPASS
    try:
        G = ox.graph_from_bbox(tile_bbox(t), network_type='drive')
    except InsufficientResponseError:
        open(_empty_path(t), 'w').close()
        return
    G = ox.add_edge_speeds(G)
    G = ox.add_edge_travel_times(G)
    tmp = tile_path(t) + '.tmp'
    ox.save_graphml(G, tmp)
    os.replace(tmp, tile_path(t))


def _run_queue():
    global _worker
    while True:
        with _lock:
            if not _queue:
                _worker = None
                return
            t = _queue[0]
        try:
            _build_tile(t)
            _errors.pop(t, None)
        except Exception as e:
            _errors[t] = type(e).__name__
            print('Kachel-Fehler', t, '-', type(e).__name__, e)
        with _lock:
            _queue.remove(t)


def request_tiles(tiles):
    # Gibt die noch fehlenden Kacheln zurück und lädt sie im Hintergrund nach
    global _worker
    missing = [t for t in tiles if not tile_ready(t)]
    with _lock:
        for t in missing:
            if t not in _queue:
                _queue.append(t)
        if missing and _worker is None:
            _worker = threading.Thread(target=_run_queue, daemon=True)
            _worker.start()
    return missing


# Graph
@functools.lru_cache(maxsize=2)  # wenig Speicher, nur 2 Ausschnitte
def _prepare(tiles):
    import osmnx as ox
    graphs = [ox.load_graphml(tile_path(t)) for t in tiles if os.path.exists(tile_path(t))]
    if not graphs:
        return None
    G = nx.compose_all(graphs)
    ids = np.array(list(G.nodes))
    xs = np.array([G.nodes[n]['x'] for n in ids], dtype=float)
    ys = np.array([G.nodes[n]['y'] for n in ids], dtype=float)
    return {'G': G, 'ids': ids, 'xs': xs, 'ys': ys}


def km_between(lon1, lat1, lon2, lat2):
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def _nearest(prep, lon, lat):
    # Nächster Knoten per k-d-Baum, der Baum wird pro Graph nur einmal gebaut
    if 'tree' not in prep:
        from scipy.spatial import cKDTree
        prep['cos'] = math.cos(math.radians(float(prep['ys'].mean())))
        prep['tree'] = cKDTree(np.c_[prep['xs'] * prep['cos'], prep['ys']])
    _, i = prep['tree'].query([lon * prep['cos'], lat])
    return prep['ids'][i]


def _route(prep, start, zones, cutoff=None):
    G, ids, xs, ys = prep['G'], prep['ids'], prep['xs'], prep['ys']
    s = _nearest(prep, start[0], start[1])
    if km_between(start[0], start[1], G.nodes[s]['x'], G.nodes[s]['y']) > MAX_SNAP_KM:
        return {'state': 'no_roads'}
    hmin, hmax = min(zones), max(zones)
    inside = {h: shapely.contains_xy(zones[h], xs, ys) for h in zones}
    if not inside[hmax][np.where(ids == s)[0][0]]:
        return {'state': 'safe'}
    blocked = set(ids[inside[hmin]].tolist()) - {s}
    H = nx.subgraph_view(G, filter_node=lambda n: n not in blocked)
    t_hit = {}  # Sekunden, bis das Feuer den Knoten erreicht
    for h in sorted(zones):
        for n in ids[inside[h]].tolist():
            t_hit.setdefault(n, h * 3600)
    safe = set(ids[~inside[hmax]].tolist())
    pred, dist = nx.dijkstra_predecessor_and_distance(H, s, weight='travel_time',
                                                       cutoff=cutoff or CUTOFF)
    for target in sorted(safe & set(dist), key=dist.get)[:300]:
        path = [target]
        while path[-1] != s:
            path.append(pred[path[-1]][0])
        path.reverse()
        if all(dist[n] <= t_hit.get(n, float('inf')) for n in path):
            slack = min((t_hit[n] - dist[n] for n in path if n in t_hit), default=None)
            coords = [(G.nodes[n]['x'], G.nodes[n]['y']) for n in path]
            return {'state': 'ok', 'line': {'type': 'LineString', 'coordinates': coords},
                    'minutes': round(dist[target] / 60, 1),
                    'slack_min': None if slack is None else round(slack / 60, 1)}
    return {'state': 'dead_end'}


def parts_of(geom):
    # Einzelne zusammenhängende Flächen (jeder Brandherd-Bereich für sich)
    return list(geom.geoms) if hasattr(geom, 'geoms') else [geom]


def escape_route(start, zones, tiles=None, cutoff=None):
    # start = (lon, lat), zones = {Stunden: mögliche Zone als Shapely-Fläche}
    if not zones:
        return {'state': 'no_fire'}
    here = Point(start)
    danger = zones[max(zones)]
    if not danger.contains(here):
        return {'state': 'safe'}
    if not tiles:
        part = next(p for p in parts_of(danger) if p.contains(here))
        tiles = tiles_for(part.bounds)
    missing = request_tiles(tiles)
    if missing:
        return {'state': 'preparing', 'ready': len(tiles) - len(missing), 'total': len(tiles)}
    prep = _prepare(tuple(tiles))
    if prep is None:
        return {'state': 'no_roads'}
    return _route(prep, start, zones, cutoff)
