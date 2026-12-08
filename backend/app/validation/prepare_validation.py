# Lädt einmal die echten verbrannten Flächen (ICNF) und den Wind von damals (Open-Meteo) und schreibt die fertige Prüf-Datei.
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone

import httpx
from shapely.geometry import Point, shape

from app.models.fire_spread import PARAMS
from app.validation import metrics, prepare_fwi

ICNF = 'https://sigservices.icnf.pt/server/rest/services/BDG/areas_ardidas/FeatureServer/3/query'
WIND = 'https://archive-api.open-meteo.com/v1/archive'
SOURCE = 'Real area: ICNF burnt-area map 2017. Wind: Open-Meteo reanalysis.'
MAX_START_KM = 3
KM_PER_DEG = 111.32

# Die zwei Brände
CASES = [
    {'id': 'pedrogao-2017', 'name': 'Pedrógão Grande, June 2017', 'object_id': 69728, 'lat': 39.9529, 'lon': -8.1585,
     'start': '2017-06-17T14:00:00Z', 'day': '2017-06-17', 'hour': 14},
    {'id': 'alvaiazere-2017', 'name': 'Alvaiázere, August 2017', 'object_id': 69732, 'lat': 39.8430, 'lon': -8.3360,
     'start': '2017-08-11T19:00:00Z', 'day': '2017-08-11', 'hour': 19},
]


# Echte Fläche holen
def fetch_real(object_id):
    r = httpx.get(ICNF, params={'where': f'OBJECTID={object_id}', 'outFields': 'OBJECTID', 'outSR': 4326,
                                'geometryPrecision': 6, 'f': 'geojson'}, timeout=120)
    r.raise_for_status()
    feats = r.json()['features']
    if len(feats) != 1:
        raise ValueError(f'Brand {object_id} nicht gefunden')
    return shape(feats[0]['geometry']).buffer(0)


# Wind von damals
def fetch_winds(case):
    # Zwei Tage laden
    day = case['day']
    end = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    r = httpx.get(WIND, params={'latitude': case['lat'], 'longitude': case['lon'], 'start_date': day,
                                'end_date': end, 'hourly': 'wind_speed_10m,wind_direction_10m',
                                'wind_speed_unit': 'kmh'}, timeout=60)
    r.raise_for_status()
    h = r.json()['hourly']
    winds = [(float(s or 0), float(d or 0) % 360) for s, d in zip(h['wind_speed_10m'], h['wind_direction_10m'])]
    return winds[case['hour']:case['hour'] + metrics.HOURS]


def convert(cases=CASES, dst=metrics.FILE, fetch_codes=prepare_fwi.fetch_codes):
    out = []
    for c in cases:
        real = fetch_real(c['object_id'])
        # Start muss im Brandgebiet liegen
        km = real.distance(Point(c['lon'], c['lat'])) * KM_PER_DEG
        if km > MAX_START_KM:
            raise ValueError(f"Startpunkt {c['id']} liegt {km:.1f} km neben der Fläche")
        winds = fetch_winds(c)
        if len(winds) < metrics.HOURS:
            raise ValueError('Zu wenig Winddaten')
        # Trockenheit nur wenn genutzt
        codes = None
        if PARAMS.g_ffmc > 0 or PARAMS.g_bui > 0:
            codes = fetch_codes(c['lat'], c['lon'], datetime.fromisoformat(c['start'].replace('Z', '+00:00')).astimezone(timezone.utc))
        out.append(metrics.build_case({**c, 'source': SOURCE}, real, winds, codes=codes))
        print(c['id'], out[-1]['covered_pct'], '% gedeckt,', out[-1]['unburnt_pct'], '% nicht verbrannt')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, 'w', encoding='utf-8') as f:
        json.dump({'cases': out}, f, separators=(',', ':'))
    return out


if __name__ == '__main__':
    convert()
    sys.exit(0)
