# Lädt vorbereitete Straßendateien, schneidet den Ausschnitt um den Brand aus und berechnet Fluchtrouten.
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
NEAR_FIRE_KM = 1.5  # Straßen so nah am aktuellen Feuer sind sehr unbeliebt
NEAR_FIRE_FACTOR = 8.0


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


def _nearest(prep, lon, lat):
    # Nächste Kreuzung, einfach über alle Punkte (Millisekunden, kein Suchbaum nötig)
    cos = math.cos(math.radians(lat))
    return int(np.argmin(((prep['xs'] - lon) * cos) ** 2 + (prep['ys'] - lat) ** 2))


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
    scale = lambda g: shapely.transform(g, lambda c: c * np.array([cos, 1.0]))
    return round(111.2 * scale(fire).distance(scale(shapely.LineString(coords))), 1)


def _route(prep, start, zones, cutoff=None):
    xs, ys, n, csr = prep['xs'], prep['ys'], prep['n'], prep['csr']
    cutoff = cutoff or CUTOFF
    s = _nearest(prep, start[0], start[1])
    if km_between(start[0], start[1], xs[s], ys[s]) > MAX_SNAP_KM:
        return {'state': 'no_roads'}
    hmin, hmax = min(zones), max(zones)
    inside = {h: shapely.contains_xy(zones[h], xs, ys) for h in zones}
    if not inside[hmax][s]:
        return {'state': 'safe'}
    # Kreuzungen im Brandgebiet und in gesperrten Bereichen fallen weg (der Start bleibt)
    gone = inside[hmin].copy()
    closed = closures()
    if closed is not None:
        gone |= shapely.contains_xy(closed, xs, ys)
    gone[s] = False
    # Sekunden, bis das Feuer die Kreuzung erreicht, und ein Aufschlag auf die Fahrzeit:
    # je früher das Feuer kommt und je näher am Brand, desto "teurer", so führt die Route vom Feuer weg
    t_hit = np.full(n, np.inf)
    mult = np.ones(n)
    for h in sorted(zones, reverse=True):
        t_hit[inside[h]] = h * 3600
        mult[inside[h]] = 1 + 9 / h if h > 0 else 10.0
    near = shapely.contains_xy(zones[hmin].buffer(NEAR_FIRE_KM / 111.2), xs, ys) & ~inside[hmin]
    mult[near] = np.maximum(mult[near], NEAR_FIRE_FACTOR)
    data = csr.data * ((mult[prep['row']] + mult[csr.indices]) / 2)
    data[gone[prep['row']] | gone[csr.indices]] = np.inf
    dist, pred = dijkstra(csr_matrix((data, csr.indices, csr.indptr), shape=(n, n)), directed=True,
                          indices=s, return_predecessors=True, limit=cutoff * float(mult.max()))
    cand = np.where(~inside[hmax] & ~gone & np.isfinite(dist))[0]
    for target in cand[np.argsort(dist[cand], kind='stable')][:500]:
        path = [int(target)]
        while path[-1] != s:
            path.append(int(pred[path[-1]]))
        path.reverse()
        real = _real_times(csr, path)
        margin = t_hit[path] - real
        if real[-1] <= cutoff and np.all(margin >= 0):
            finite = margin[np.isfinite(margin)]
            coords = [(float(xs[i]), float(ys[i])) for i in path]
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
