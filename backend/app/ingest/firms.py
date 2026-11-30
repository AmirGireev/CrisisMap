# Holt Brand-Hotspots der NASA (FIRMS) und behält nur Punkte auf dem Festland.
import csv
import io
import os

import httpx

from app.region import BBOX_LAND, bbox_str, in_land


def fetch(days=1):
    key = os.environ['FIRMS_MAP_KEY']
    url = (f'https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/'
           f'VIIRS_SNPP_NRT/{bbox_str(BBOX_LAND)}/{days}')
    try:
        r = httpx.get(url, timeout=60)
        r.raise_for_status()
    except httpx.HTTPError:
        # Meldung ohne URL, sonst stünde der Key im Log
        raise RuntimeError('FIRMS-Abfrage fehlgeschlagen') from None
    reader = csv.DictReader(io.StringIO(r.text))
    if not reader.fieldnames or 'latitude' not in reader.fieldnames:
        raise RuntimeError('FIRMS-Antwort ungültig (Key prüfen)')
    out = []
    for row in reader:
        try:
            lat, lon = float(row['latitude']), float(row['longitude'])
            d, t = row['acq_date'], row['acq_time']
            frp = float(row['frp'])
        except (KeyError, TypeError, ValueError):
            continue
        if not in_land(lat, lon):
            continue
        out.append({'id': f'firms-{lat}-{lon}-{d}-{t}', 'type': 'fire',
                    'lat': lat, 'lon': lon, 'severity': frp, 'ts': f'{d} {t}'})
    return out
