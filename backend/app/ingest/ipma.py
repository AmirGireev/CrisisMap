# Holt die Warnungen des portugiesischen Wetterdienstes IPMA: Wind, Wellen, Regen (Rot als Flood), Hitze und Kälte, Gelb zählt als kleines Ereignis.
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from app.ingest.common import build, clean
from app.region import in_sea_box

WARNINGS_URL = 'https://api.ipma.pt/open-data/forecast/warnings/warnings_www.json'
AREAS_URL = 'https://api.ipma.pt/open-data/distrits-islands.json'
SOURCE = 'IPMA'
VALID = timedelta(hours=3)
TZ = ZoneInfo('Europe/Lisbon')
# Warnarten
KINDS = {'Vento': ('wind', 'storm', 'Winter storm'),
         'Agitação Marítima': ('sea', 'storm', 'Winter storm'),
         'Precipitação': ('flood', 'flood', 'Heavy rain'),
         'Tempo Quente': ('heat', 'temperature', 'Heat warning'),
         'Tempo Frio': ('cold', 'temperature', 'Cold warning')}
# Stufen
LEVELS = {'yellow': 3.0, 'orange': 6.0, 'red': 9.0}
RED_LABEL = {'flood': 'Flood'}
AREAS_TTL = 86400
_areas = None


def areas():
    # Warngebiete laden
    global _areas
    if _areas and time.time() - _areas[0] < AREAS_TTL:
        return _areas[1]
    r = httpx.get(AREAS_URL, timeout=30)
    r.raise_for_status()
    out = {}
    for a in r.json().get('data', []):
        try:
            out.setdefault(str(a['idAreaAviso']), (float(a['latitude']), float(a['longitude']), clean(a['local'], 60)))
        except (KeyError, TypeError, ValueError):
            continue
    if not out:
        raise ValueError('Keine Warngebiete')
    _areas = (time.time(), out)
    return out


def local_time(text):
    return datetime.fromisoformat(text).replace(tzinfo=TZ).astimezone(timezone.utc)


# Aktive Warnungen
def fetch(now=None):
    now = now or datetime.now(timezone.utc)
    r = httpx.get(WARNINGS_URL, timeout=30)
    r.raise_for_status()
    where = areas()
    out = {}
    for w in r.json():
        try:
            kind = KINDS.get(w['awarenessTypeName'])
            level = str(w['awarenessLevelID']).lower()
            area = where.get(str(w['idAreaAviso']))
            if not kind or level not in LEVELS or not area:
                continue
            start, end = local_time(w['startTime']), local_time(w['endTime'])
            # Nur laufende
            if not start <= now < end:
                continue
            lat, lon, local = area
            ev = build(id=f"ipma-{kind[0]}-{clean(w['idAreaAviso'], 10)}", type=kind[1], lat=lat, lon=lon,
                       severity=LEVELS[level], ts=start, valid_until=min(end, now + VALID), source=SOURCE,
                       props={'kind': RED_LABEL.get(kind[0], kind[2]) if level == 'red' else kind[2], 'place': local, 'alert': level.capitalize()}, minor=level == 'yellow')
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        # Höhere Stufe gewinnt
        if ev and in_sea_box(lat, lon) and (ev.id not in out or ev.severity > out[ev.id].severity):
            out[ev.id] = ev
    return list(out.values())
