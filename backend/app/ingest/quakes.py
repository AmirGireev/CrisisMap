# Holt aktuelle Erdbeben des IPMA ab Stärke 1,5 für Portugal und das Küstenmeer, gültig 24 Stunden, unter 2,5 als kleines Ereignis.
from datetime import datetime, timedelta, timezone

import httpx

from app.ingest import ipma
from app.ingest.common import build, clean
from app.region import in_sea_box

URL = 'https://api.ipma.pt/open-data/observation/seismic/7.json'
SEISMIC = 'IPMA seismic'
MIN_MAG = 1.5
MINOR_BELOW = 2.5
VALID = timedelta(hours=24)
WINDOW = timedelta(days=8)


def fetch(now=None):
    now = now or datetime.now(timezone.utc)
    r = httpx.get(URL, timeout=30)
    r.raise_for_status()
    out = {}
    for q in r.json().get('data', []):
        try:
            mag, lat, lon = float(q['magnitud']), float(q['lat']), float(q['lon'])
            ts = ipma.local_time(q['time'])
            # Zu schwach oder alt
            if mag < MIN_MAG or ts < now - WINDOW or ts > now + timedelta(hours=1):
                continue
            props = {'place': clean(q.get('obsRegion') or '', 60)}
            if isinstance(q.get('depth'), (int, float)):
                props['depth_km'] = float(q['depth'])
            ev = build(id=clean(f"ipma-quake-{q['time']}-{lat:.2f}-{lon:.2f}", 100), type='earthquake', lat=lat,
                       lon=lon, severity=mag, ts=ts, valid_until=ts + VALID, source=SEISMIC, props=props,
                       minor=mag < MINOR_BELOW)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if ev and in_sea_box(lat, lon):
            out[ev.id] = ev
    return list(out.values())
