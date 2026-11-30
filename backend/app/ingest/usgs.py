# Holt aktuelle Erdbeben aus dem USGS-Dienst für Portugal und das Küstenmeer.
import httpx
from datetime import datetime, timedelta, timezone

from app.region import BBOX_SEA, in_sea_box

URL = 'https://earthquake.usgs.gov/fdsnws/event/1/query'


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
            ev = {'id': 'usgs-' + str(f['id']), 'type': 'earthquake', 'lat': lat, 'lon': lon,
                  'severity': float(p.get('mag') or 0), 'ts': str(p['time']),
                  'props': {'place': p.get('place'), 'depth_km': depth}}
        except (KeyError, TypeError, ValueError):
            continue
        if in_sea_box(lat, lon):
            out.append(ev)
    return out
