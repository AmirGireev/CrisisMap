# Rechnet Prognose, Fluchtrouten und Orts-Warnungen mit eigenen Test-Bränden, nur im Speicher.
import threading
import time

from app import db, services
from app.region import in_land
from app.routing import precompute

CACHE_TTL = 300
CACHE_SIZE = 16
_cache = {}
_lock = threading.Lock()


# Nur an Land
def extra_points(points):
    return [{'lat': round(p.lat, 3), 'lon': round(p.lon, 3), 'severity': 20.0, 'ts': db.iso(db.now())}
            for p in points if in_land(p.lat, p.lon)]


# Echt plus Test
def all_points(extra):
    return db.list_events('fire') + extra


def zones(extra):
    return services.zones_from(services.build_forecast(all_points(extra)))


def warnings(extra):
    # Eine Rechnung gleichzeitig
    points = all_points(extra)
    # Zwischenspeicher
    key = (tuple(sorted((p['lat'], p['lon']) for p in extra)), tuple(sorted(p['id'] for p in points if 'id' in p)))
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
        out = precompute.warnings_for(points, services.zones_from(services.build_forecast(points)))
        if len(_cache) >= CACHE_SIZE:
            _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
        _cache[key] = (time.time(), out)
        return out
