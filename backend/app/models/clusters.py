# Bündelt nahe Brand-Hotspots zu einzelnen Brandherden (ohne sklearn, das spart ca. 90 MB Arbeitsspeicher).
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from shapely.geometry import MultiPoint


# Nahe Punkte verbinden
def _labels(points, eps_km):
    lat, lon = np.radians([p['lat'] for p in points]), np.radians([p['lon'] for p in points])
    xyz = np.column_stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    chord = 2 * np.sin(eps_km / 6371.0 / 2)
    pairs = cKDTree(xyz).query_pairs(chord, output_type='ndarray')
    n = len(points)
    graph = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
    return connected_components(graph, directed=False)[1]


def fire_clusters(points, eps_km=2.0):
    if not points:
        return []
    groups = {}
    for p, label in zip(points, _labels(points, eps_km)):
        groups.setdefault(int(label), []).append(p)
    out = []
    for pts in groups.values():
        # Umriss und Mitte
        hull = MultiPoint([(p['lon'], p['lat']) for p in pts]).convex_hull.buffer(0.005)
        c = hull.centroid
        times = [p['ts'] for p in pts if p.get('ts')]
        out.append({'id': f'fire-{c.y:.2f}-{c.x:.2f}', 'hull': hull, 'centroid': c,
                    'frp': sum(p['severity'] for p in pts), 'hotspots': len(pts),
                    'first_ts': min(times, default=None), 'last_ts': max(times, default=None)})
    return out
