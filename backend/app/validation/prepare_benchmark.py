# Lädt einmal viele echte Brände (ICNF-Fläche, NASA-FIRMS-Hotspots, Wind von Open-Meteo) für den fairen Test und schreibt data/validation/benchmark.json.
import csv
import io
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import shapely
from shapely.geometry import Point, mapping, shape

ICNF = 'https://sigservices.icnf.pt/server/rest/services/BDG/areas_ardidas/FeatureServer/%d/query'
FIRMS = 'https://firms.modaps.eosdis.nasa.gov/api/area/csv/%s/VIIRS_SNPP_SP/%s/2/%s'
FORECAST = 'https://historical-forecast-api.open-meteo.com/v1/forecast'
ERA5 = 'https://archive-api.open-meteo.com/v1/archive'
# Jahr und Ebene beim ICNF
LAYERS = {2017: 3, 2018: 2, 2019: 1, 2020: 0, 2021: 15, 2022: 17, 2023: 18, 2024: 19, 2025: 20}
# Nur Brände, die nach etwa 3 bis 15 Stunden vorbei waren
WHERE = 'AreaHaPoly>=150 AND Duracao_m>=180 AND Duracao_m<=900'
LIMIT = 150
SEED = 7
MODELS = ['best_match', 'ecmwf_ifs025', 'icon_eu', 'meteofrance_seamless', 'gfs_seamless', 'era5']
WIND_HOURS = 16
MAX_HOURS = 12
MIN_HOURS = 3
MAX_HOTSPOTS = 300
HERE = os.path.dirname(__file__)
CACHE = os.path.join(HERE, '..', '..', 'data', 'raw', 'benchmark')
OUT = os.path.join(HERE, '..', '..', 'data', 'validation', 'benchmark.json')
LISBON = ZoneInfo('Europe/Lisbon')


# ICNF-Zeit ist Ortszeit
def to_utc(ms):
    naive = datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)
    return naive.replace(tzinfo=LISBON).astimezone(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def get(url, **params):
    # Fehler ohne Adresse (kann einen Schlüssel enthalten)
    try:
        r = httpx.get(url, params=params or None, timeout=120)
        r.raise_for_status()
        return r
    except httpx.HTTPError as e:
        raise RuntimeError(f'Abruf fehlgeschlagen: {type(e).__name__}') from None


# Brände auflisten
def list_fires():
    out = []
    for year, layer in LAYERS.items():
        r = get(ICNF % layer, where=WHERE, outFields='OBJECTID,Cod_ANEPC,DH_Inicio,DH_Fim,AreaHaPoly,PI_Conc,PI_Local',
               returnGeometry='false', f='json').json()
        for f in r.get('features', []):
            a = f['attributes']
            if a.get('DH_Inicio') and a.get('DH_Fim'):
                out.append({'year': year, 'layer': layer, 'oid': a['OBJECTID'], 'start': to_utc(a['DH_Inicio']),
                            'end': to_utc(a['DH_Fim']), 'area_ha': a['AreaHaPoly'],
                            'name': f"{a.get('PI_Conc') or ''}, {a.get('PI_Local') or ''}".strip(', ')[:80]})
    random.Random(SEED).shuffle(out)
    return out[:LIMIT]


def fetch_real(layer, oid):
    r = get(ICNF % layer, where=f'OBJECTID={oid}', outFields='OBJECTID', outSR=4326, geometryPrecision=5,
            maxAllowableOffset=0.0005, f='geojson').json()
    feats = r['features']
    if len(feats) != 1:
        raise ValueError('Fläche nicht gefunden')
    return shape(feats[0]['geometry']).buffer(0)


# Erste Hotspots im Brandgebiet
def fetch_hotspots(real, start, end, key):
    w, s, e, n = real.bounds
    box = f'{w - 0.05:.3f},{s - 0.05:.3f},{e + 0.05:.3f},{n + 0.05:.3f}'
    text = get(FIRMS % (key, box, start.date().isoformat())).text
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or 'latitude' not in reader.fieldnames:
        raise RuntimeError('FIRMS-Antwort ungültig')
    area = real.buffer(0.01)
    groups = {}
    for row in reader:
        try:
            lat, lon = float(row['latitude']), float(row['longitude'])
            ts = datetime.strptime(f"{row['acq_date']} {row['acq_time'].zfill(4)}", '%Y-%m-%d %H%M').replace(tzinfo=timezone.utc)
            frp = float(row['frp'])
        except (KeyError, ValueError):
            continue
        if row.get('confidence', '') == 'l' or not (start - timedelta(minutes=30) <= ts <= end) or not area.contains(Point(lon, lat)):
            continue
        groups.setdefault(ts, []).append({'lat': lat, 'lon': lon, 'severity': frp})
    if not groups:
        return None, []
    t0 = min(groups)
    return t0, groups[t0][:MAX_HOTSPOTS]


# Wind ab der Erkennung
def fetch_wind(model, lat, lon, t0):
    day = t0.date()
    params = {'latitude': round(lat, 1), 'longitude': round(lon, 1), 'start_date': day.isoformat(),
              'end_date': (day + timedelta(days=1 + (t0.hour + WIND_HOURS) // 24)).isoformat(), 'hourly': 'wind_speed_10m,wind_direction_10m',
              'wind_speed_unit': 'kmh'}
    if model == 'era5':
        h = get(ERA5, **params).json()['hourly']
    else:
        h = get(FORECAST, **params, models=model).json()['hourly']
        # Modellnamen heißen je nach Modell anders
        names = [k for k in h if k.startswith('wind_speed_10m')]
        if not names:
            return None
        h = {'wind_speed_10m': h[names[0]], 'wind_direction_10m': h[names[0].replace('speed', 'direction')]}
    i = t0.hour
    out = list(zip(h['wind_speed_10m'][i:i + WIND_HOURS], h['wind_direction_10m'][i:i + WIND_HOURS]))
    if len(out) < WIND_HOURS or any(s is None or d is None for s, d in out):
        return None
    return [[round(float(s), 1), round(float(d) % 360)] for s, d in out]


# Einen Brand fertig machen
def build_fire(f, key):
    real = fetch_real(f['layer'], f['oid'])
    t0, spots = fetch_hotspots(real, f['start'], f['end'], key)
    if not spots:
        return None, 'keine Hotspots'
    hours = min(MAX_HOURS, int((f['end'] - t0).total_seconds() // 3600))
    if hours < MIN_HOURS:
        return None, 'zu kurz nach der Erkennung'
    c = shapely.MultiPoint([(p['lon'], p['lat']) for p in spots]).centroid
    winds = {}
    for m in MODELS:
        try:
            w = fetch_wind(m, c.y, c.x, t0)
        except (RuntimeError, KeyError, ValueError):
            w = None
        if w:
            winds[m] = w
        time.sleep(0.2)
    if not winds:
        return None, 'kein Wind'
    return {'id': f"{f['year']}-{f['oid']}", 'name': f['name'], 'year': f['year'], 'area_km2': round(f['area_ha'] / 100, 1),
            'start': iso(f['start']), 'end': iso(f['end']), 't0': iso(t0), 'hours': hours, 'hotspots': spots,
            'winds': winds, 'real': mapping(shapely.set_precision(real, 1e-5))}, None


def convert(fires=None, key=None, dst=OUT, cache=CACHE):
    key = key or os.environ['FIRMS_MAP_KEY']
    fires = fires if fires is not None else list_fires()
    os.makedirs(cache, exist_ok=True)
    done, skipped = [], {}
    for n, f in enumerate(fires, 1):
        path = os.path.join(cache, f"{f['year']}-{f['oid']}.json")
        # Schon geladen
        if os.path.exists(path):
            with open(path, encoding='utf-8') as fh:
                fire, why = json.load(fh)
        else:
            try:
                fire, why = build_fire(f, key)
            except (RuntimeError, ValueError, KeyError) as e:
                fire, why = None, f'Fehler: {e}'
            with open(path, 'w', encoding='utf-8') as fh:
                json.dump([fire, why], fh, separators=(',', ':'))
        if fire:
            done.append(fire)
        else:
            skipped[why] = skipped.get(why, 0) + 1
        print(f'{n}/{len(fires)}', 'ok' if fire else why, flush=True)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, 'w', encoding='utf-8') as fh:
        json.dump({'fires': done, 'skipped': skipped}, fh, separators=(',', ':'))
    print(len(done), 'Brände gespeichert, übersprungen:', skipped)
    return done


if __name__ == '__main__':
    from dotenv import load_dotenv
    load_dotenv()
    if not os.environ.get('FIRMS_MAP_KEY'):
        sys.exit('FIRMS_MAP_KEY fehlt in backend/.env')
    convert()
