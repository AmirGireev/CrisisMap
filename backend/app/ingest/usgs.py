# Holt aktuelle Erdbeben (USGS) für Portugal und das Küstenmeer, gültig 7 Tage.
from datetime import datetime, timedelta, timezone

import httpx

from app.ingest.common import build, clean
from app.region import BBOX_SEA, in_sea_box

URL = 'https://earthquake.usgs.gov/fdsnws/event/1/query'
VALID = timedelta(days=7)


def fetch(hours=24, min_mag=2.5):
    w, s, e, n = BBOX_SEA
    start = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime('%Y-%m-%dT%H:%M:%S')
    params = {'format': 'geojson', 'starttime': start, 'minmagnitude': min_mag,
              'minlongitude': w, 'minlatitude': s, 'maxlongitude': e, 'maxlatitude': n,
              'orderby': 'time'}
    r = httpx.get(URL, params=params, timeout=30)
    r.raise_for_status()
    out = []
    for f in r.json().get('features', []):
        try:
            lon, lat, depth = f['geometry']['coordinates'][:3]
            lat, lon = float(lat), float(lon)
            p = f['properties']
            ts = datetime.fromtimestamp(float(p['time']) / 1000, timezone.utc)
            ev = build(id='usgs-' + clean(f['id'], 100), type='earthquake', lat=lat, lon=lon,
                       severity=float(p.get('mag') or 0), ts=ts, valid_until=ts + VALID,
                       source='USGS', props={'place': clean(p.get('place') or ''),
                                             'depth_km': float(depth)})
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        if ev and in_sea_box(lat, lon):
            out.append(ev)
    return out
