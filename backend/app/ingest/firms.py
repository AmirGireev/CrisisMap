# Holt Brand-Hotspots der NASA (FIRMS), nur an Land in Portugal, gültig 24 Stunden.
import csv
import io
import os
from datetime import datetime, timedelta, timezone

import httpx

from app.ingest.common import build, clean
from app.region import BBOX_LAND, bbox_str, in_land

VALID = timedelta(hours=24)


def fetch(days=5):
    # Schlüssel nur im Backend
    key = os.environ['FIRMS_MAP_KEY']
    url = (f'https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/'
           f'VIIRS_SNPP_NRT/{bbox_str(BBOX_LAND)}/{days}')
    try:
        r = httpx.get(url, timeout=60)
        r.raise_for_status()
    except httpx.HTTPError:
        # Fehler ohne URL
        raise RuntimeError('FIRMS-Abfrage fehlgeschlagen') from None
    # CSV lesen
    reader = csv.DictReader(io.StringIO(r.text))
    if not reader.fieldnames or 'latitude' not in reader.fieldnames:
        raise RuntimeError('FIRMS-Antwort ungültig (Key prüfen)')
    out = []
    for row in reader:
        try:
            lat, lon = float(row['latitude']), float(row['longitude'])
            d, t = row['acq_date'], row['acq_time'].zfill(4)
            ts = datetime.strptime(f'{d} {t}', '%Y-%m-%d %H%M').replace(tzinfo=timezone.utc)
            frp = float(row['frp'])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        # Nur Land
        if not in_land(lat, lon):
            continue
        ev = build(id=f'firms-{lat}-{lon}-{d}-{t}', type='fire', lat=lat, lon=lon, severity=frp,
                   ts=ts, valid_until=ts + VALID, source='NASA FIRMS',
                   props={'confidence': clean(row.get('confidence', ''), 20)})
        if ev:
            out.append(ev)
    return out
