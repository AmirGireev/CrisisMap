# Holt die Warnungen des portugiesischen Wetterdienstes IPMA: Wind und Wellen (ab Orange) als Atlantik-Stürme, Starkregen (nur Rot) als Überschwemmung.
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from app.ingest.common import build, clean
from app.region import in_sea_box

WARNINGS_URL = 'https://api.ipma.pt/open-data/forecast/warnings/warnings_www.json'
AREAS_URL = 'https://api.ipma.pt/open-data/distrits-islands.json'
SOURCE = 'IPMA'
VALID = timedelta(hours=3)  # wird bei jedem Abruf erneuert, danach verfällt die Meldung
TZ = ZoneInfo('Europe/Lisbon')
KINDS = {'Vento': ('wind', 'storm', 'Winter storm', ('orange', 'red')),
         'Agitação Marítima': ('sea', 'storm', 'Winter storm', ('orange', 'red')),
         'Precipitação': ('flood', 'flood', 'Flood', ('red',))}  # Regen zählt erst bei Rot
LEVELS = {'orange': 6.0, 'red': 9.0}  # gelb ist zu häufig, erst Orange gilt als Sturm
AREAS_TTL = 86400
_areas = None


def areas():
    # Pro Warngebiet der erste Ort der IPMA-Liste (Bezirkshauptstadt) als Punkt auf der Karte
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


def _local(text):
    return datetime.fromisoformat(text).replace(tzinfo=TZ).astimezone(timezone.utc)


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
            if not kind or level not in kind[3] or not area:
                continue
            start, end = _local(w['startTime']), _local(w['endTime'])
            if not start <= now < end:
                continue
            lat, lon, local = area
            ev = build(id=f"ipma-{kind[0]}-{clean(w['idAreaAviso'], 10)}", type=kind[1], lat=lat, lon=lon,
                       severity=LEVELS[level], ts=start, valid_until=min(end, now + VALID), source=SOURCE,
                       props={'kind': kind[2], 'place': local, 'alert': level.capitalize()})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if ev and in_sea_box(lat, lon):
            out[ev.id] = ev
    return list(out.values())
