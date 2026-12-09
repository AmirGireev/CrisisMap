# Vergleicht die berechnete Feuerzone mit der echten verbrannten Fläche und liest die fertige Prüf-Datei.
import functools
import json
from datetime import datetime
import math
import os

import shapely
from shapely.affinity import scale
from shapely.geometry import MultiPoint, mapping, shape
from shapely.ops import unary_union

from app.models.clusters import fire_clusters
from app.models import fwi
from app.models.fire_spread import PARAMS, mean_wind, zones
from app.schema import BenchmarkSummary, ValidationCase

FILE = os.environ.get('VALIDATION_FILE') or os.path.join(
    os.path.dirname(__file__), '..', '..', 'data', 'validation', 'validation.json')
SUMMARY_FILE = os.environ.get('BENCHMARK_SUMMARY_FILE') or os.path.join(
    os.path.dirname(__file__), '..', '..', 'data', 'validation', 'benchmark_summary.json')
HOURS = 12
SOURCE = 'Real area: ICNF burnt-area map. Hotspots: NASA FIRMS. Wind: Open-Meteo.'
KM_PER_DEG = 111.32


def has_file():
    return os.path.exists(FILE)


# In Kilometer umrechnen
def _km(geom, lat):
    return scale(geom, xfact=KM_PER_DEG * math.cos(math.radians(lat)), yfact=KM_PER_DEG, origin=(0, 0))


def compare(real, modeled):
    lat = real.centroid.y
    r, m = _km(real, lat), _km(modeled, lat)
    hit = r.intersection(m).area
    # Anteile in Prozent
    union = r.union(m).area
    return {'real_km2': r.area, 'estimate_km2': m.area,
            'covered_pct': 100 * hit / r.area if r.area else 0.0,
            'unburnt_pct': 100 * (1 - hit / m.area) if m.area else 0.0,
            'iou_pct': 100 * hit / union if union else 0.0}


# Zone aus Startpunkt und Wind
def model_zones(lat, lon, winds, hours=HOURS, dry=1.0):
    cluster = fire_clusters([{'lat': lat, 'lon': lon, 'severity': 1, 'ts': None}])[0]
    likely, possible, _ = zones(cluster, winds, hours, dry)
    return likely, possible


# Nur mögliche Zone
def model_zone(lat, lon, winds, hours=HOURS, dry=1.0):
    return model_zones(lat, lon, winds, hours, dry)[1]


# Kleiner speichern
def _round(geom):
    return shapely.set_precision(geom, 1e-5)


# Einen Fall bauen
def build_case(meta, real, winds, simplify=0.0008, codes=None):
    likely, zone = model_zones(meta['lat'], meta['lon'], winds, HOURS, fwi.dry_factor(codes, PARAMS.g_ffmc, PARAMS.g_bui))
    scores = compare(real, zone)
    speed, wind_from = mean_wind(winds, HOURS)
    return {'id': meta['id'], 'name': meta['name'], 'start': meta['start'], 'lat': meta['lat'], 'lon': meta['lon'],
            'hours': HOURS, 'wind_kmh': round(speed, 1), 'wind_from': round(wind_from),
            'real_km2': round(scores['real_km2'], 1), 'estimate_km2': round(scores['estimate_km2'], 1),
            'covered_pct': round(scores['covered_pct']), 'unburnt_pct': round(scores['unburnt_pct']),
            'real': mapping(_round(real.simplify(simplify))), 'modeled': mapping(_round(zone)),
            'modeled_likely': mapping(_round(likely)), 'source': meta['source'], 'estimate': True}


# Fall aus einem Brand der Test-Dateien (Zone über die echte Dauer)
def build_fire_case(fire, wind='best_match', simplify=0.0008):
    real = shape(fire['real'])
    winds = [tuple(w) for w in fire['winds'][wind]]
    clusters = fire_clusters([{**h, 'ts': None} for h in fire['hotspots']])
    parts = [zones(c, winds, fire['hours'], 1.0) for c in clusters]
    likely, zone = unary_union([p[0] for p in parts]), unary_union([p[1] for p in parts])
    scores = compare(real, zone)
    speed, wind_from = mean_wind(winds, fire['hours'])
    centre = MultiPoint([(h['lon'], h['lat']) for h in fire['hotspots']]).centroid
    place = fire['name'].split(',')[0].strip() or 'Fire'
    month = datetime.fromisoformat(fire['start'].replace('Z', '+00:00')).strftime('%b %Y')
    return {'id': fire['id'], 'name': f"{place}, {month} · {fire['area_km2']:.0f} km²"[:120], 'start': fire['t0'],
            'lat': centre.y, 'lon': centre.x, 'hours': int(fire['hours']), 'wind_kmh': round(speed, 1),
            'wind_from': round(wind_from), 'real_km2': round(scores['real_km2'], 1),
            'estimate_km2': round(scores['estimate_km2'], 1), 'covered_pct': round(scores['covered_pct']),
            'unburnt_pct': round(scores['unburnt_pct']), 'real': mapping(_round(real.simplify(simplify))),
            'modeled': mapping(_round(zone)), 'modeled_likely': mapping(_round(likely)), 'source': SOURCE, 'estimate': True}


# Durchschnitt lesen
@functools.lru_cache(maxsize=1)
def load_summary():
    try:
        with open(SUMMARY_FILE, encoding='utf-8') as f:
            return BenchmarkSummary(**json.load(f)).model_dump(mode='json')
    except (OSError, ValueError):
        return None


# Datei lesen
@functools.lru_cache(maxsize=1)
def load():
    with open(FILE, encoding='utf-8') as f:
        raw = json.load(f)
    # Jeden Fall prüfen
    cases = [ValidationCase(**c).model_dump(mode='json') for c in raw['cases']]
    for c in cases:
        shape(c['real'])
        shape(c['modeled'])
        shape(c['modeled_likely'])
    return cases
