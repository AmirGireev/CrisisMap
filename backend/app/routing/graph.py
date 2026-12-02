# Lädt vorbereitete Straßendateien, schneidet den Ausschnitt um den Brand aus und berechnet Fluchtrouten.
import contextlib
import functools
import json
import math
import os

import numpy as np
import shapely
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import Point, box, shape
from shapely.ops import unary_union

from app import region
from app.region import BBOX_LAND

DATA = os.path.join(os.path.dirname(__file__), '..', '..', 'data')
ROADS_DIR = os.environ.get('ROADS_DIR') or os.path.join(DATA, 'roads')
CLOSURES_FILE = os.path.join(DATA, 'closures.geojson')
TILE = 0.25  # Grad, feste Kacheln wie beim Vorbereiten der Straßen
PAD = float(os.environ.get('ROUTE_PAD') or 0.3)  # Ausschnitt um die Zone, ca. 33 km
MAX_SNAP_KM = 3  # weiter als das von der nächsten Straße = keine Route
CUTOFF = 4 * 3600  # Fahrzeit-Grenze der Suche in Sekunden
START_M = 250  # auch Kreuzungen bis so nah am Klick (Meter) kommen als Start in Frage
START_K = 8
ACCESS_MS = 10  # m/s vom Klick bis zur Straße
MAX_TARGETS = 500  # so viele Ziele werden höchstens der Reihe nach geprüft
NEAR_FIRE_KM = 1.5  # Straßen so nah am aktuellen Feuer sind sehr unbeliebt
NEAR_FIRE_PEAK = 15.0  # Aufschlag direkt am Feuer, nimmt bis NEAR_FIRE_KM auf 1 ab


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


@functools.lru_cache(maxsize=1)  # wenig Speicher, nur 1 Ausschnitt
def _prepare(tiles):
    # Kacheln nacheinander lesen und gleich zusammenführen, damit nie alles doppelt im Speicher liegt
    parts = []
    for t in tiles:
        with np.load(tile_path(t)) as f:
            if len(f['nid']):
                parts.append((f['nid'], f['xy'], f['u'], f['v'], f['t']))
    if not parts:
        return None
    uniq, first, inv = np.unique(np.concatenate([p[0] for p in parts]), return_index=True,
                                 return_inverse=True)
    n = len(uniq)
    inv = inv.astype(np.int32)
    xy = np.concatenate([p[1] for p in parts])[first]
    offs = np.cumsum([0] + [len(p[0]) for p in parts])
    u = np.concatenate([inv[int(o) + p[2]] for o, p in zip(offs, parts)])
    v = np.concatenate([inv[int(o) + p[3]] for o, p in zip(offs, parts)])
    t = np.concatenate([p[4] for p in parts])
    del parts, inv
    # Kanten, die in zwei Kacheln stehen, nur einmal, mit der kürzesten Zeit
    key = u.astype(np.int64) * n + v
    order = np.lexsort((t, key))
    key = key[order]
    keep = order[np.r_[True, key[1:] != key[:-1]]]
    del key, order
    return make_prep(xy[:, 0], xy[:, 1], u[keep], v[keep], t[keep])


def make_prep(xs, ys, u, v, t):
    # Ein Ausschnitt: Koordinaten der Kreuzungen und die Kanten als fertige Matrix (von, nach, Sekunden)
    n = len(xs)
    csr = csr_matrix((np.asarray(t, dtype=np.float64),
                      (np.asarray(u, dtype=np.int32), np.asarray(v, dtype=np.int32))), shape=(n, n))
    csr.sort_indices()
    return {'xs': np.asarray(xs, dtype=np.float32), 'ys': np.asarray(ys, dtype=np.float32), 'n': n,
            'csr': csr, 'row': np.repeat(np.arange(n, dtype=np.int32), np.diff(csr.indptr))}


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


def _starts(prep, lon, lat):
    # Die nächsten Kreuzungen um den Klick (Meter): nicht nur die eine nächste, sie kann eine Einbahn-Rampe sein
    d = np.hypot((prep['xs'] - lon) * math.cos(math.radians(lat)) * 111320.0, (prep['ys'] - lat) * 110570.0)
    k = min(START_K, len(d))
    idx = np.argpartition(d, k - 1)[:k]
    idx = idx[np.argsort(d[idx])]
    idx = idx[d[idx] <= max(START_M, d[idx[0]])]
    order = np.argsort(idx)
    return idx[order].astype(np.int32), d[idx][order]


def _real_times(csr, path):
    # Echte Fahrzeit (Sekunden) bis zu jeder Kreuzung des Weges
    t = [0.0]
    for a, b in zip(path, path[1:]):
        lo, hi = csr.indptr[a], csr.indptr[a + 1]
        t.append(t[-1] + csr.data[lo + np.searchsorted(csr.indices[lo:hi], b)])
    return np.array(t)


def _fire_km(fire, coords):
    # Kleinster Abstand der Route zum aktuellen Brandgebiet in km (grob, mit Breitenkorrektur)
    cos = math.cos(math.radians(coords[0][1]))

    def scale(g):
        return shapely.transform(g, lambda c: c * np.array([cos, 1.0]))
    return round(111.2 * scale(fire).distance(scale(shapely.LineString(coords))), 1)


def _fire_penalty(zones, inside, xs, ys):
    # Sekunden, bis das Feuer die Kreuzung erreicht, und ein Aufschlag auf die Fahrzeit:
    # je früher das Feuer kommt und je näher am Brand, desto "teurer", so führt die Route vom Feuer weg
    hmin = min(zones)
    t_hit = np.full(len(xs), np.inf)
    mult = np.ones(len(xs))
    for h in sorted(zones, reverse=True):
        t_hit[inside[h]] = h * 3600
        mult[inside[h]] = 1 + 9 / h if h > 0 else 10.0
    near = np.where(shapely.contains_xy(zones[hmin].buffer(NEAR_FIRE_KM / 111.2), xs, ys) & ~inside[hmin])[0]
    if len(near):
        km = 111.2 * shapely.distance(zones[hmin], shapely.points(xs[near], ys[near]))
        mult[near] = np.maximum(mult[near], 1 + (NEAR_FIRE_PEAK - 1) * np.clip(1 - km / NEAR_FIRE_KM, 0, 1))
    return t_hit, mult


def _path(pred, target, n):
    # Weg vom gedachten Startpunkt n bis zum Ziel, ohne den Startpunkt selbst
    path = [int(target)]
    while path[-1] != n:
        path.append(int(pred[path[-1]]))
    return path[::-1][1:]


_zone_cache = {'on': False, 'entry': None}


@contextlib.contextmanager
def zone_cache():
    # Viele Routen mit denselben Zonen (Orts-Prüfung): die Rechnung pro Kreuzung nur einmal machen
    _zone_cache['on'] = True
    try:
        yield
    finally:
        _zone_cache['on'] = False
        _zone_cache['entry'] = None


def _zone_data(prep, zones, closed):
    # Alles, was nur von Ausschnitt und Zonen abhängt, nicht vom Startpunkt
    key = tuple(sorted((h, id(g)) for h, g in zones.items()))
    e = _zone_cache['entry']
    if e and e['prep'] is prep and e['key'] == key and e['closed'] is closed:
        return e
    xs, ys, csr, row = prep['xs'], prep['ys'], prep['csr'], prep['row']
    inside = {h: shapely.contains_xy(zones[h], xs, ys) for h in zones}
    # Kreuzungen im Brandgebiet und in gesperrten Bereichen fallen weg
    gone = inside[min(zones)].copy()
    if closed is not None:
        gone |= shapely.contains_xy(closed, xs, ys)
    t_hit, mult = _fire_penalty(zones, inside, xs, ys)
    e = {'prep': prep, 'zones': dict(zones), 'closed': closed, 'key': key, 'inside': inside, 'gone': gone,
         'gone_edge': gone[row] | gone[csr.indices], 't_hit': t_hit, 'mult': mult,
         'base': csr.data * ((mult[row] + mult[csr.indices]) / 2)}
    if _zone_cache['on']:
        _zone_cache['entry'] = e
    return e


def _route(prep, start, zones, cutoff=None):
    xs, ys, n, csr, row = prep['xs'], prep['ys'], prep['n'], prep['csr'], prep['row']
    cutoff = cutoff or CUTOFF
    starts, meters = _starts(prep, start[0], start[1])
    s = int(starts[np.argmin(meters)])
    if meters.min() / 1000 > MAX_SNAP_KM:
        return {'state': 'no_roads'}
    hmin, hmax = min(zones), max(zones)
    z = _zone_data(prep, zones, closures())
    inside, t_hit, mult, gone = z['inside'], z['t_hit'], z['mult'], z['gone']
    if not inside[hmax][s]:
        return {'state': 'safe'}
    data = z['base'].copy()
    data[z['gone_edge']] = np.inf
    if gone[starts].any():
        # Die Startkreuzungen bleiben befahrbar, auch wenn sie schon im Brandgebiet liegen
        gone = gone.copy()
        gone[starts] = False
        opened = np.zeros(n, dtype=bool)
        opened[starts] = True
        sel = opened[row] | opened[csr.indices]
        data[sel] = z['base'][sel]
        data[sel & (gone[row] | gone[csr.indices])] = np.inf
    # Ein gedachter Startpunkt (Knoten n) führt zu den Startkreuzungen, je weiter weg, desto teurer
    access = meters / ACCESS_MS
    graph = csr_matrix((np.concatenate([data, access * mult[starts]]),
                        np.concatenate([csr.indices, starts]),
                        np.append(csr.indptr, csr.indptr[-1] + len(starts))), shape=(n + 1, n + 1))
    dist, pred = dijkstra(graph, directed=True, indices=n, return_predecessors=True,
                          limit=cutoff * float(mult.max()))
    cand = np.where(~inside[hmax] & ~gone & np.isfinite(dist[:n]))[0]
    if len(cand) > MAX_TARGETS:
        # Nur die nächsten Ziele brauchen eine Reihenfolge, nicht alle erreichbaren Kreuzungen
        cand = np.sort(cand[np.argpartition(dist[cand], MAX_TARGETS - 1)[:MAX_TARGETS]])
    for target in cand[np.argsort(dist[cand], kind='stable')]:
        nodes = _path(pred, target, n)
        real = access[starts == nodes[0]][0] + _real_times(csr, nodes)
        margin = t_hit[nodes] - real
        if real[-1] <= cutoff and np.all(margin >= 0):
            finite = margin[np.isfinite(margin)]
            coords = [(float(xs[i]), float(ys[i])) for i in nodes]
            return {'state': 'ok', 'line': {'type': 'LineString', 'coordinates': coords},
                    'minutes': round(float(real[-1]) / 60, 1),
                    'slack_min': round(float(finite.min()) / 60, 1) if len(finite) else None,
                    'fire_km': _fire_km(zones[hmin], coords) if len(coords) > 1 else 0.0}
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
