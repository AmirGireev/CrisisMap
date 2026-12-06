# Berechnet die geschätzte Ausbreitung eines Feuers als wahrscheinliche und mögliche Zone.
import math

from shapely.geometry import Polygon
from shapely.ops import unary_union

# Ausbreitungs-Faktoren
K_BASE, K_WIND, LB_PER_KMH, LB_MAX = 0.1, 0.15, 0.1, 8
DIR_BASE, DIR_PER_H, DIR_MAX = 15, 2, 45
SPD_BASE, SPD_PER_H, SPD_MAX = 0.15, 0.02, 0.5


def ellipse(lat, lon, wind_kmh, wind_from_deg, hours):
    # Weite nach vorn
    head_km = (K_BASE + K_WIND * wind_kmh) * hours
    # Länge zu Breite
    lb = min(1 + LB_PER_KMH * wind_kmh, LB_MAX)
    e = math.sqrt(1 - 1 / lb ** 2)
    a = head_km / (1 + e)
    b = a / lb
    # Windrichtung
    bearing = math.radians((wind_from_deg + 180) % 360)
    kx = 111.32 * math.cos(math.radians(lat))
    pts = []
    # Ellipse zeichnen
    for t in range(0, 360, 10):
        x = a * math.cos(math.radians(t)) + a * e
        y = b * math.sin(math.radians(t))
        east = x * math.sin(bearing) + y * math.cos(bearing)
        north = x * math.cos(bearing) - y * math.sin(bearing)
        pts.append((lon + east / kx, lat + north / 111.32))
    return Polygon(pts)


def mean_wind(winds, hours):
    ws = winds[:max(hours, 1)] or [(0, 0)]
    spd = sum(w[0] for w in ws) / len(ws)
    # Wind mitteln
    sx = sum(w[0] * math.sin(math.radians(w[1])) for w in ws)
    sy = sum(w[0] * math.cos(math.radians(w[1])) for w in ws)
    return spd, math.degrees(math.atan2(sx, sy)) % 360


# Kern und Möglich
def band(cluster, winds, hours):
    spd, direction = mean_wind(winds, hours)
    if hours == 0:
        return cluster['hull'], cluster['hull'], direction
    c = cluster['centroid']
    core = unary_union([cluster['hull'], ellipse(c.y, c.x, spd, direction, hours)])
    # Unsicherheit wächst
    dd = min(DIR_BASE + DIR_PER_H * hours, DIR_MAX)
    ds = min(SPD_BASE + SPD_PER_H * hours, SPD_MAX)
    shapes = [core]
    # Varianten überlagern
    for turn in (-dd, 0, dd):
        for f in (1 - ds, 1, 1 + ds):
            shapes.append(ellipse(c.y, c.x, spd * f, (direction + turn) % 360, hours))
    return core, unary_union(shapes), direction
