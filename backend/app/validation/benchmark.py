# Prüft das Ausbreitungsmodell an vielen echten Bränden und zeigt Mittelwerte, auch im Vergleich zum alten Modell mit Mittelwind.
import json
import os
import statistics
import sys

from shapely.geometry import shape
from shapely.ops import unary_union

from app.models import fwi
from app.models.clusters import fire_clusters
from app.models.fire_spread import (
    DIR_BASE, DIR_MAX, DIR_PER_H, PARAMS, SPD_BASE, SPD_MAX, SPD_PER_H, band, ellipse, mean_wind)
from app.validation.metrics import compare

FILE = os.environ.get('BENCHMARK_FILE') or os.path.join(
    os.path.dirname(__file__), '..', '..', 'data', 'validation', 'benchmark.json')
METRICS = ('covered_pct', 'unburnt_pct', 'iou_pct')


def load(path=None):
    with open(path or FILE, encoding='utf-8') as f:
        return json.load(f)['fires']


# Alter Stand (nur ein Mittelwind für alle Stunden)
def band_mean(cluster, winds, hours, dry=1.0, p=None):
    spd, direction = mean_wind(winds, hours)
    c = cluster['centroid']
    core = unary_union([cluster['hull'], ellipse(c.y, c.x, spd, direction, hours)])
    dd = min(DIR_BASE + DIR_PER_H * hours, DIR_MAX)
    ds = min(SPD_BASE + SPD_PER_H * hours, SPD_MAX)
    shapes = [core]
    for turn in (-dd, 0, dd):
        for f in (1 - ds, 1, 1 + ds):
            shapes.append(ellipse(c.y, c.x, spd * f, (direction + turn) % 360, hours))
    return core, unary_union(shapes), direction


MODELS = {'mean wind': band_mean, 'hourly wind': band}


# Zone für einen Brand
def zone(fire, wind, model=band, key='possible', p=None):
    p = p or PARAMS
    winds = [tuple(w) for w in fire['winds'][wind]]
    pts = [{**h, 'ts': None} for h in fire['hotspots']]
    dry = fwi.dry_factor(fire.get('fwi'), p.g_ffmc, p.g_bui)
    parts = []
    for cl in fire_clusters(pts):
        core, possible, _ = model(cl, winds, fire['hours'], dry, p)
        parts.append(possible if key == 'possible' else core)
    return unary_union(parts)


def score(fire, wind, model=band, p=None):
    real = shape(fire['real'])
    s = compare(real, zone(fire, wind, model, 'possible', p))
    return {'id': fire['id'], **{k: s[k] for k in METRICS}}


def summary(rows):
    if not rows:
        return None
    out = {'n': len(rows)}
    for k in METRICS:
        vals = [r[k] for r in rows]
        out[k] = {'mean': round(statistics.mean(vals), 1), 'median': round(statistics.median(vals), 1)}
    return out


# Alle Kombinationen messen
def run(fires, models=MODELS, p=None):
    table = {}
    winds = sorted({w for f in fires for w in f['winds']})
    for name, model in models.items():
        for wind in winds:
            rows = [score(f, wind, model, p) for f in fires if wind in f['winds']]
            table[(name, wind)] = summary(rows)
    return table


def show(table):
    print(f"{'model':<12}{'wind':<22}{'fires':>6}{'covered %':>11}{'not burnt %':>13}{'overlap %':>11}")
    for (name, wind), s in sorted(table.items(), key=lambda kv: -kv[1]['iou_pct']['mean']):
        print(f"{name:<12}{wind:<22}{s['n']:>6}{s['covered_pct']['median']:>11}"
              f"{s['unburnt_pct']['median']:>13}{s['iou_pct']['median']:>11}")


if __name__ == '__main__':
    if not os.path.exists(FILE):
        sys.exit('Keine benchmark.json: erst app.validation.prepare_benchmark starten')
    show(run(load()))
