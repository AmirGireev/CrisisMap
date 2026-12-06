# Rechnet Prognose, Schutzgebiets-Alarme und Orts-Warnungen für die aktuelle Lage und für ein Was-wäre-wenn mit anderem Wind.
import time

from app import db, services, testfires
from app.protected import natura
from app.report import gemini
from app.routing import precompute

CACHE_TTL = 300
CACHE_SIZE = 16
SIM_WITH_REPORT = False
SIM_PLACES = 10
_cache = {}


def snap(req):
    # Regler runden
    return round(req.speed_factor * 10) / 10, float(round(req.turn_deg / 5) * 5)


def situation(points, speed=1.0, turn=0.0, warnings=None, max_places=None):
    forecast = services.build_forecast(points, speed_factor=speed, turn_deg=turn)
    zones = services.zones_from(forecast)
    return {'forecast': forecast, 'alerts': natura.alerts(forecast),
            'warnings': warnings if warnings is not None else precompute.warnings_for(points, zones, None, max_places)}


def _view(s):
    return {'zones': services.to_geojson(s['forecast']), 'alerts': s['alerts'], 'warnings': s['warnings']}


def current_report():
    points = db.list_events('fire')
    s = situation(points, warnings=precompute.warnings())
    return gemini.report(gemini.facts(points, s['forecast'], s['alerts'], s['warnings']))


def _scenario(speed, turn):
    return {'speed_factor': speed, 'turn_deg': turn} if (speed, turn) != (1.0, 0.0) else None


def quick(speed, turn, extra=()):
    # Schneller Teil
    points = testfires.all_points(list(extra))
    if not points:
        return {'state': 'no_fire'}
    computing = {'state': 'computing', 'places': []}
    after = situation(points, speed, turn, warnings=computing)
    if not after['forecast']:
        return {'state': 'unavailable'}
    before = situation(points, warnings=computing if extra else precompute.warnings())
    return {'state': 'ok', 'params': {'speed_factor': speed, 'turn_deg': turn},
            'before': _view(before), 'after': _view(after), 'report': None}


def simulate(speed, turn, extra=()):
    points = testfires.all_points(list(extra))
    if not points:
        return {'state': 'no_fire'}
    key = (speed, turn, tuple(sorted(p['id'] for p in points if 'id' in p)),
           tuple(sorted((p['lat'], p['lon']) for p in extra)))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    after = situation(points, speed, turn, max_places=SIM_PLACES)
    if not after['forecast']:
        return {'state': 'unavailable'}
    before = situation(points, warnings=testfires.warnings(list(extra)) if extra else precompute.warnings())
    out = {'state': 'ok', 'params': {'speed_factor': speed, 'turn_deg': turn},
           'before': _view(before), 'after': _view(after),
           'report': gemini.report(gemini.facts(points, after['forecast'], after['alerts'], after['warnings'],
                                                _scenario(speed, turn))) if SIM_WITH_REPORT else None}
    if len(_cache) >= CACHE_SIZE:
        _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
    _cache[key] = (time.time(), out)
    return out
