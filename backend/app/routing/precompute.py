# Rechnet Zonen und Orts-Warnungen alle 15 Minuten vor und legt sie in der Datenbank ab.
import threading

from shapely import wkb

from app import db, services
from app.routing import places

MAX_AGE_MIN = 20
_lock = threading.Lock()


def warnings_for(points, zones, now=None, max_places=None):
    if not points:
        return {'state': 'no_fire', 'places': []}
    if not zones:
        return {'state': 'unavailable', 'places': []}
    if max_places:
        return places.check_places(zones, now or db.now(), max_places)
    return places.check_places(zones, now or db.now())


# Alles vorrechnen
def run():
    points = db.list_events('fire')
    zones = services.zones_from(services.build_forecast(points))
    warnings = warnings_for(points, zones)
    db.save_result('zones', {str(h): g.wkb_hex for h, g in zones.items()})
    db.save_result('warnings', warnings)
    return warnings


# Nur frische
def _fresh(key):
    r = db.load_result(key)
    if r and (db.now() - r[0]).total_seconds() < MAX_AGE_MIN * 60:
        return r[1]
    return None


def current_zones():
    stored = _fresh('zones')
    if stored is None:
        return None
    return {int(h): wkb.loads(bytes.fromhex(x)) for h, x in stored.items()}


def _background():
    try:
        run()
    except Exception as e:
        print('Vorberechnung fehlgeschlagen -', type(e).__name__, e)
    finally:
        _lock.release()


# Fertige Warnungen
def warnings():
    stored = _fresh('warnings')
    if stored is not None:
        return stored
    if _lock.acquire(blocking=False):
        threading.Thread(target=_background, daemon=True).start()
    old = db.load_result('warnings')
    return old[1] if old else {'state': 'computing', 'places': []}
