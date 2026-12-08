# Fügt jedem Test-Brand die Trockenheit (Fire Weather Index) der Tage davor hinzu, aus dem Wetter-Verlauf von Open-Meteo (kein Schlüssel nötig).
import json
import sys
import time
from datetime import datetime, timedelta, timezone

import shapely

from app.models import fwi, weather
from app.validation import benchmark, prepare_benchmark as pb

HOURLY = 'temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation'


def fetch_codes(lat, lon, t0):
    day = t0.date()
    h = pb.get(pb.ERA5, latitude=round(lat, 1), longitude=round(lon, 1), timezone='GMT', hourly=HOURLY,
               start_date=(day - timedelta(days=weather.FWI_DAYS)).isoformat(), end_date=day.isoformat()).json()['hourly']
    codes = fwi.run(weather.noon_days(h, t0))
    return {k: round(v, 2) for k, v in codes.items()} if codes else None


def convert(path=None, fetch=fetch_codes):
    path = path or benchmark.FILE
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    missing = 0
    for n, fire in enumerate(data['fires'], 1):
        if fire.get('fwi'):
            continue
        c = shapely.MultiPoint([(p['lon'], p['lat']) for p in fire['hotspots']]).centroid
        t0 = datetime.fromisoformat(fire['t0'].replace('Z', '+00:00')).astimezone(timezone.utc)
        try:
            fire['fwi'] = fetch(c.y, c.x, t0)
        except (RuntimeError, KeyError, ValueError):
            fire['fwi'] = None
        missing += fire['fwi'] is None
        print(f"{n}/{len(data['fires'])}", 'ok' if fire['fwi'] else 'ohne Wetter', flush=True)
        time.sleep(0.2)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, separators=(',', ':'))
    print('fertig, ohne Wetter:', missing)
    return data


if __name__ == '__main__':
    convert()
    sys.exit(0)
