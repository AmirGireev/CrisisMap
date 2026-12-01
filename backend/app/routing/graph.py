# Lädt vorbereitete Straßendateien, schneidet den Ausschnitt um den Brand aus und berechnet Fluchtrouten.
import functools
import json
import math
import os

import networkx as nx
import numpy as np
import shapely
from shapely.geometry import Point, box, shape
from shapely.ops import unary_union

from app import region
from app.region import BBOX_LAND

DATA = os.path.join(os.path.dirname(__file__), '..', '..', 'data')
ROADS_DIR = os.environ.get('ROADS_DIR') or os.path.join(DATA, 'roads')
CLOSURES_FILE = os.path.join(DATA, 'closures.geojson')
TILE = 0.25  # Grad, feste Kacheln wie beim Vorbereiten der Straßen
PAD = 0.45  # Ausschnitt um die Zone, ca. 50 km
MAX_SNAP_KM = 3  # weiter als das von der nächsten Straße = keine Route
CUTOFF = 4 * 3600  # Fahrzeit-Grenze der Suche in Sekunden


# Kacheln
@functools.lru_cache(maxsize=1)
def land_tiles():
    land = region.land_geometry()
    w, s, e, n = BBOX_LAND
    return frozenset(
        (ix, iy)
        for ix in range(math.floor(w / TILE), math.floor(e / TILE) + 1)
        for iy in range(math.floor(s / TILE), math.floor(n / TILE) + 1)
        if box(ix * TILE, iy * TILE, (ix + 1) * TILE, (iy + 1) * TILE).intersects(land))


def tile_bbox(t, overlap=0.0):
    ix, iy = t
    return (ix * TILE - overlap, iy * TILE - overlap, (ix + 1) * TILE + overlap,
            (iy + 1) * TILE + overlap)


def tiles_for(bounds):
    # Alle Kacheln mit Land im Ausschnitt um die Zone
    w, s, e, n = bounds
    bw, bs, be, bn = BBOX_LAND
    w, s, e, n = max(w - PAD, bw), max(s - PAD, bs), min(e + PAD, be), min(n + PAD, bn)
    if w >= e or s >= n:
        return []
    land = land_tiles()
    return [t for t in ((ix, iy)
                        for ix in range(math.floor(w / TILE), math.floor((e - 1e-9) / TILE) + 1)
                        for iy in range(math.floor(s / TILE), math.floor((n - 1e-9) / TILE) + 1))
            if t in land]


def tile_path(t):
    return os.path.join(ROADS_DIR, f'tile_{t[0]}_{t[1]}.npz')


def missing_tiles(tiles):
    return [t for t in tiles if not os.path.exists(tile_path(t))]


def roads_available():
    return os.path.isdir(ROADS_DIR) and any(f.endswith('.npz') for f in os.listdir(ROADS_DIR))


# Straßen aus den Dateien
@functools.lru_cache(maxsize=64)
def _load_tile(t):
    with np.load(tile_path(t)) as f:
        return {k: f[k] for k in ('nid', 'xy', 'u', 'v', 't')}


@functools.lru_cache(maxsize=2)  # wenig Speicher, nur 2 Ausschnitte
def _prepare(tiles):
    parts = [p for p in (_load_tile(t) for t in tiles) if len(p['nid'])]
    if not parts:
        return None
    nid = np.concatenate([p['nid'] for p in parts])
    xy = np.concatenate([p['xy'] for p in parts])
    uniq, first, inv = np.unique(nid, return_index=True, return_inverse=True)
    offs = np.cumsum([0] + [len(p['nid']) for p in parts])
    u = np.concatenate([inv[o + p['u']] for o, p in zip(offs, parts)])
    v = np.concatenate([inv[o + p['v']] for o, p in zip(offs, parts)])
    t = np.concatenate([p['t'] for p in parts])
    G = nx.DiGraph()
    G.add_nodes_from(range(len(uniq)))
    G.add_weighted_edges_from(zip(u.tolist(), v.tolist(), t.tolist()), weight='travel_time')
    return {'G': G, 'ids': np.arange(len(uniq)), 'xs': xy[first, 0].astype(float),
            'ys': xy[first, 1].astype(float)}


@functools.lru_cache(maxsize=1)
def _closures(mtime):
    with open(CLOSURES_FILE, encoding='utf-8') as f:
        feats = json.load(f)['features']
    geoms = []
    for ft in feats:
        try:
            g = shape(ft['geometry'])
            if g.geom_type in ('Polygon', 'MultiPolygon') and not g.is_empty:
                geoms.append(g if g.is_valid else g.buffer(0))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
    return unary_union(geoms) if geoms else None


def closures():
    # Gesperrte Bereiche (Polygone), Datei ist optional
    try:
        return _closures(os.path.getmtime(CLOSURES_FILE))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def km_between(lon1, lat1, lon2, lat2):
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def _nearest(prep, lon, lat):
    # Nächster Knoten per k-d-Baum, der Baum wird pro Ausschnitt nur einmal gebaut
    if 'tree' not in prep:
        from scipy.spatial import cKDTree
        prep['cos'] = math.cos(math.radians(float(prep['ys'].mean())))
        prep['tree'] = cKDTree(np.c_[prep['xs'] * prep['cos'], prep['ys']])
    _, i = prep['tree'].query([lon * prep['cos'], lat])
    return int(prep['ids'][i])


def _route(prep, start, zones, cutoff=None):
    G, ids, xs, ys = prep['G'], prep['ids'], prep['xs'], prep['ys']
    s = _nearest(prep, start[0], start[1])
    if km_between(start[0], start[1], xs[s], ys[s]) > MAX_SNAP_KM:
        return {'state': 'no_roads'}
    hmin, hmax = min(zones), max(zones)
    inside = {h: shapely.contains_xy(zones[h], xs, ys) for h in zones}
    if not inside[hmax][s]:
        return {'state': 'safe'}
    # Kreuzungen im Brandgebiet und in gesperrten Bereichen fallen weg
    gone = inside[hmin]
    closed = closures()
    if closed is not None:
        gone = gone | shapely.contains_xy(closed, xs, ys)
    blocked = set(ids[gone].tolist()) - {s}
    H = nx.subgraph_view(G, filter_node=lambda n: n not in blocked)
    t_hit = {}  # Sekunden, bis das Feuer den Knoten erreicht
    for h in sorted(zones):
        for n in ids[inside[h]].tolist():
            t_hit.setdefault(n, h * 3600)
    safe = set(ids[~inside[hmax]].tolist()) - blocked
    pred, dist = nx.dijkstra_predecessor_and_distance(H, s, weight='travel_time',
                                                       cutoff=cutoff or CUTOFF)
    for target in sorted(safe & set(dist), key=dist.get)[:300]:
        path = [target]
        while path[-1] != s:
            path.append(pred[path[-1]][0])
        path.reverse()
        if all(dist[n] <= t_hit.get(n, float('inf')) for n in path):
            slack = min((t_hit[n] - dist[n] for n in path if n in t_hit), default=None)
            coords = [(float(xs[n]), float(ys[n])) for n in path]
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
    if tiles is None:
        part = next(p for p in parts_of(danger) if p.contains(here))
        tiles = tiles_for(part.bounds)
    if not tiles:
        return {'state': 'no_roads'}
    if missing_tiles(tiles):
        return {'state': 'unavailable'}
    try:
        prep = _prepare(tuple(sorted(tiles)))
    except (OSError, ValueError, KeyError):
        return {'state': 'unavailable'}
    if prep is None:
        return {'state': 'no_roads'}
    return _route(prep, start, zones, cutoff)
