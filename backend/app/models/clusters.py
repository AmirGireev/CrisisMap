# Bündelt nahe Brand-Hotspots zu einzelnen Brandherden.
import numpy as np
from shapely.geometry import MultiPoint
from sklearn.cluster import DBSCAN


def fire_clusters(points, eps_km=2.0):
    if not points:
        return []
    X = np.radians([[p['lat'], p['lon']] for p in points])
    labels = DBSCAN(eps=eps_km / 6371.0, min_samples=1, metric='haversine').fit_predict(X)
    groups = {}
    for p, label in zip(points, labels):
        groups.setdefault(int(label), []).append(p)
    out = []
    for pts in groups.values():
        hull = MultiPoint([(p['lon'], p['lat']) for p in pts]).convex_hull.buffer(0.005)
        c = hull.centroid
        times = [p['ts'] for p in pts if p.get('ts')]
        out.append({'id': f'fire-{c.y:.2f}-{c.x:.2f}', 'hull': hull, 'centroid': c,
                    'frp': sum(p['severity'] for p in pts), 'hotspots': len(pts),
                    'first_ts': min(times, default=None), 'last_ts': max(times, default=None)})
    return out
