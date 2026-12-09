# Berechnet die geschätzte Ausbreitung eines Feuers als wahrscheinliche und mögliche Zone, Stunde für Stunde mit dem Wind dieser Stunde.
import json
import math
import os
from dataclasses import dataclass, fields

import numpy as np
import shapely
from shapely.geometry import Polygon
from shapely.ops import unary_union

from app.models import zone_scale

# Ausbreitungs-Faktoren
K_BASE, K_WIND, LB_PER_KMH, LB_MAX = 0.1, 0.15, 0.1, 8
DIR_BASE, DIR_PER_H, DIR_MAX = 15, 2, 45
SPD_BASE, SPD_PER_H, SPD_MAX = 0.15, 0.02, 0.5
KM_LAT = 111.32
PARAMS_FILE = os.environ.get('MODEL_PARAMS_FILE') or os.path.join(
    os.path.dirname(__file__), '..', '..', 'data', 'validation', 'model_params.json')
# Grobe Form (Punkte pro Ellipse)
HOUR_STEP = 15
SIMPLIFY_DEG = 0.0001


# Einstellbare Werte (ohne Datei die Grundwerte)
@dataclass(frozen=True)
class Params:
    k_base: float = K_BASE
    k_wind: float = K_WIND
    g_ffmc: float = 0.0
    g_bui: float = 0.0
    dir_scale: float = 1.0
    spd_scale: float = 1.0


def load_params(path=PARAMS_FILE):
    try:
        with open(path, encoding='utf-8') as f:
            raw = json.load(f)
        known = {x.name for x in fields(Params)}
        p = Params(**{k: float(v) for k, v in raw.items() if k in known})
    except (OSError, ValueError, TypeError):
        return Params()
    ok = 0 < p.k_base < 2 and 0 <= p.k_wind < 2 and 0 <= p.g_ffmc <= 5 and 0 <= p.g_bui <= 5 and 0.2 <= p.dir_scale <= 3 and 0.2 <= p.spd_scale <= 3
    return p if ok else Params()


PARAMS = load_params()


# Ellipse in Kilometern
def ellipse_km(wind_kmh, wind_from_deg, hours, step=10, k_base=K_BASE, k_wind=K_WIND, dry=1.0):
    # Weite nach vorn
    head_km = (k_base + k_wind * wind_kmh) * hours * dry
    # Länge zu Breite
    lb = min(1 + LB_PER_KMH * wind_kmh, LB_MAX)
    e = math.sqrt(1 - 1 / lb ** 2)
    a = head_km / (1 + e)
    b = a / lb
    # Windrichtung
    bearing = math.radians((wind_from_deg + 180) % 360)
    t = np.radians(np.arange(0, 360, step))
    x = a * np.cos(t) + a * e
    y = b * np.sin(t)
    return np.column_stack([x * math.sin(bearing) + y * math.cos(bearing),
                            x * math.cos(bearing) - y * math.sin(bearing)])


def ellipse(lat, lon, wind_kmh, wind_from_deg, hours):
    pts = ellipse_km(wind_kmh, wind_from_deg, hours)
    kx = KM_LAT * math.cos(math.radians(lat))
    return Polygon([(lon + east / kx, lat + north / KM_LAT) for east, north in pts])


def mean_wind(winds, hours):
    ws = winds[:max(hours, 1)] or [(0, 0)]
    spd = sum(w[0] for w in ws) / len(ws)
    # Wind mitteln
    sx = sum(w[0] * math.sin(math.radians(w[1])) for w in ws)
    sy = sum(w[0] * math.cos(math.radians(w[1])) for w in ws)
    return spd, math.degrees(math.atan2(sx, sy)) % 360


# Umriss der Punkte (gegen den Uhrzeigersinn, unten links beginnend)
def _convex(pts):
    pts = np.array(shapely.convex_hull(shapely.multipoints(pts)).exterior.coords)[:-1]
    return _ccw(pts)


def _ccw(pts):
    x, y = pts[:, 0], pts[:, 1]
    if np.dot(x, np.append(y[1:], y[0])) - np.dot(y, np.append(x[1:], x[0])) < 0:
        pts = pts[::-1]
    i = int(np.lexsort((pts[:, 0], pts[:, 1]))[0])
    return np.vstack([pts[i:], pts[:i]])


# Zwei runde Formen zusammenschieben
def _minkowski(p, q):
    edges = np.vstack([np.diff(np.vstack([p, p[:1]]), axis=0), np.diff(np.vstack([q, q[:1]]), axis=0)])
    order = np.argsort(np.arctan2(edges[:, 1], edges[:, 0]) % (2 * math.pi), kind='stable')
    return np.vstack([p[0] + q[0], p[0] + q[0] + np.cumsum(edges[order], axis=0)])[:-1]


# Jede Stunde dazurechnen
def _grow(start, winds, hours, p, dry, speed_factor=1.0, turn_deg=0.0):
    pts = start
    for k in range(hours):
        spd, d = winds[min(k, len(winds) - 1)]
        step = ellipse_km(spd * speed_factor, (d + turn_deg) % 360, 1, HOUR_STEP, p.k_base, p.k_wind, dry)
        pts = _minkowski(pts, _ccw(step))
    return pts


def _to_polygon(pts, cx, cy):
    kx = KM_LAT * math.cos(math.radians(cy))
    return Polygon([(cx + east / kx, cy + north / KM_LAT) for east, north in pts]).simplify(SIMPLIFY_DEG)


# Start-Umriss in km
def _start(cluster):
    c = cluster['centroid']
    kx = KM_LAT * math.cos(math.radians(c.y))
    ring = np.array(cluster['hull'].simplify(0.002).exterior.coords)[:-1]
    return _convex(np.column_stack([(ring[:, 0] - c.x) * kx, (ring[:, 1] - c.y) * KM_LAT]))


# Nur der Kern (schnell, zum Eichen)
def core_zone(cluster, winds, hours, dry=1.0, p=None):
    c = cluster['centroid']
    return _to_polygon(_grow(_start(cluster), winds or [(0, 0)], hours, p or PARAMS, dry), c.x, c.y)


# Kern und Möglich
def band(cluster, winds, hours, dry=1.0, p=None):
    p = p or PARAMS
    spd, direction = mean_wind(winds, hours)
    if hours == 0:
        return cluster['hull'], cluster['hull'], direction
    c = cluster['centroid']
    start = _start(cluster)
    winds = winds or [(0, 0)]
    core = _to_polygon(_grow(start, winds, hours, p, dry), c.x, c.y)
    # Unsicherheit wächst
    dd = min(DIR_BASE + DIR_PER_H * hours, DIR_MAX) * p.dir_scale
    ds = min(min(SPD_BASE + SPD_PER_H * hours, SPD_MAX) * p.spd_scale, 0.9)
    shapes = [core]
    # Varianten überlagern
    for turn in (-dd, 0, dd):
        for f in (1 - ds, 1, 1 + ds):
            if turn or f != 1:
                shapes.append(_to_polygon(_grow(start, winds, hours, p, dry, f, turn), c.x, c.y))
    return core, unary_union(shapes), direction


# Wahrscheinlich und möglich mit eigenem Tempo
def zones(cluster, winds, hours, dry=1.0, p=None):
    p = p or PARAMS
    if hours == 0:
        return band(cluster, winds, hours, dry, p)
    m_like, m_poss = zone_scale.scales()
    core = core_zone(cluster, winds, hours, dry * m_like, p)
    _, possible, direction = band(cluster, winds, hours, dry * m_poss, p)
    return core, unary_union([core, possible]), direction
