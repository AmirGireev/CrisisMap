# Holt echte aktuelle Sturmmeldungen (Tropenstürme) von GDACS, solange GDACS sie als aktiv führt.
from datetime import datetime, timedelta, timezone

import httpx

from app.ingest.common import build, clean
from app.region import in_sea_box

URL = 'https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH'
SOURCE = 'GDACS'
VALID = timedelta(hours=3)


def _utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def fetch(now=None):
    now = now or datetime.now(timezone.utc)
    # Letzte 14 Tage
    params = {'eventlist': 'TC', 'alertlevel': 'Green;Orange;Red',
              'fromdate': (now - timedelta(days=14)).strftime('%Y-%m-%d'),
              'todate': (now + timedelta(days=1)).strftime('%Y-%m-%d')}
    r = httpx.get(URL, params=params, timeout=30)
    r.raise_for_status()
    out = []
    for f in r.json().get('features', []):
        try:
            p = f['properties']
            # Nur aktive
            if str(p.get('iscurrent')).lower() != 'true' or p.get('eventtype') != 'TC':
                continue
            lon, lat = f['geometry']['coordinates'][:2]
            lat, lon = float(lat), float(lon)
            wind = float((p.get('severitydata') or {}).get('severity') or 0)
            ts = min(_utc(p['datemodified']), now)
            ev = build(id=f"gdacs-TC-{int(p['eventid'])}", type='storm', lat=lat, lon=lon,
                       severity=min(wind / 20, 10), ts=ts, valid_until=now + VALID,
                       source=SOURCE,
                       props={'kind': 'Tropical storm', 'name': clean(p.get('name', '')), 'wind_kmh': round(wind),
                              'alert': clean(p.get('alertlevel', ''), 10)})
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        # Nur Portugal-Gebiet
        if ev and in_sea_box(lat, lon):
            out.append(ev)
    return out
