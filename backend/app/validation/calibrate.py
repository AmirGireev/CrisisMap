# Stellt die Zahlen des Modells an einem Teil der echten Brände ein (Kern, Trockenheit, Breite der möglichen Zone) und prüft sie an den übrigen.
import json
import statistics
import sys
from dataclasses import asdict, replace

from shapely.geometry import shape
from shapely.ops import unary_union

from app.models import fwi
from app.models.clusters import fire_clusters
from app.models.fire_spread import PARAMS, PARAMS_FILE, Params, band, core_zone
from app.validation import benchmark
from app.validation import metrics
from app.validation.metrics import compare

# Mindestens so viel der echten Fläche soll in der möglichen Zone liegen (Median in Prozent)
TARGET_COVER = 70
WIDTHS = [0.2, 0.3, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 2.5, 3.0]
FACTORS = [0.4, 0.6, 0.8, 1.25, 1.6, 2.5]
ADDS = [-1.0, -0.5, -0.25, 0.25, 0.5, 1.0]
LIMITS = {'k_base': (0.01, 1.0), 'k_wind': (0.0, 1.0), 'g_ffmc': (0.0, 3.0), 'g_bui': (0.0, 3.0)}
MIN_GAIN = 0.5
# Schritte werden pro Runde kleiner
STEP_SHRINK = 0.6


# Jeder dritte Brand zum Prüfen
def split(fires):
    ordered = sorted(fires, key=lambda f: f['id'])
    return [f for i, f in enumerate(ordered) if i % 3 != 0], [f for i, f in enumerate(ordered) if i % 3 == 0]


# Einmal vorbereiten
def prepare(fires, wind):
    out = []
    for f in fires:
        if wind not in f['winds']:
            continue
        clusters = fire_clusters([{**h, 'ts': None} for h in f['hotspots']])
        out.append({'clusters': clusters, 'winds': [tuple(w) for w in f['winds'][wind]], 'hours': f['hours'],
                    'real': shape(f['real']), 'codes': f.get('fwi')})
    return out


def _dry(f, p):
    return fwi.dry_factor(f['codes'], p.g_ffmc, p.g_bui)


def core_iou(prep, p):
    vals = []
    for f in prep:
        z = unary_union([core_zone(cl, f['winds'], f['hours'], _dry(f, p), p) for cl in f['clusters']])
        vals.append(compare(f['real'], z)['iou_pct'])
    return statistics.mean(vals)


def possible_scores(prep, p):
    rows = []
    for f in prep:
        z = unary_union([band(cl, f['winds'], f['hours'], _dry(f, p), p)[1] for cl in f['clusters']])
        rows.append(compare(f['real'], z))
    return {k: statistics.median([r[k] for r in rows]) for k in ('covered_pct', 'unburnt_pct', 'iou_pct')}


def _candidates(name, value, scale=1.0):
    lo, hi = LIMITS[name]
    if name.startswith('g_'):
        vals = [value + a * scale for a in ADDS]
    elif value == 0:
        vals = [0.02, 0.05, 0.1]
    else:
        vals = [value * f ** scale for f in FACTORS]
    return [round(min(max(v, lo), hi), 4) for v in vals if v != value]


# Schritt für Schritt besser
def fit_core(prep, start, rounds=3, log=print):
    p, best = start, core_iou(prep, start)
    for r in range(rounds):
        moved = False
        for name in LIMITS:
            for v in _candidates(name, getattr(p, name), STEP_SHRINK ** r):
                q = replace(p, **{name: v})
                score = core_iou(prep, q)
                if score > best + 1e-3:
                    p, best, moved = q, score, True
        log(f'Runde {r + 1}: Kern-Überlappung {best:.1f} %')
        if not moved:
            break
    return p


# Breite der möglichen Zone
def fit_width(prep, p, target=TARGET_COVER):
    chosen = WIDTHS[-1]
    for w in WIDTHS:
        if possible_scores(prep, replace(p, dir_scale=w, spd_scale=w))['covered_pct'] >= target:
            chosen = w
            break
    return replace(p, dir_scale=chosen, spd_scale=chosen)


def fit(fires, wind, start=None, rounds=3, target=TARGET_COVER, log=print):
    prep = prepare(fires, wind)
    return fit_width(prep, fit_core(prep, start or PARAMS, rounds, log), target)


def report(name, prep, p):
    s = possible_scores(prep, p)
    print(f"{name:<22}{len(prep):>5}{core_iou(prep, p):>12.1f}{s['covered_pct']:>11.0f}{s['unburnt_pct']:>13.0f}{s['iou_pct']:>10.1f}")
    return s


# Durchschnitt speichern
def write_summary(prep, wind, p, path=None):
    s = possible_scores(prep, p)
    data = {'n': len(prep), 'wind': wind, 'covered_pct': round(s['covered_pct'], 1),
            'unburnt_pct': round(s['unburnt_pct'], 1), 'iou_pct': round(s['iou_pct'], 1)}
    with open(path or metrics.SUMMARY_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1)
    return data


def main(wind='best_match', save=False, path=benchmark.FILE, summary=False):
    fires = [f for f in benchmark.load(path) if wind in f['winds']]
    train, test = split(fires)
    print(f'{len(train)} Brände zum Einstellen, {len(test)} zum Prüfen, Wind: {wind}')
    p = fit(train, wind)
    print('\n' + f"{'':<22}{'n':>5}{'core %':>12}{'covered %':>11}{'not burnt %':>13}{'overlap %':>10}")
    prep_t, prep_v = prepare(train, wind), prepare(test, wind)
    old_t, old_v = core_iou(prep_t, PARAMS), core_iou(prep_v, PARAMS)
    report('Einstellen: vorher', prep_t, PARAMS)
    report('Einstellen: nachher', prep_t, p)
    report('Prüfen: vorher', prep_v, PARAMS)
    s_new = report('Prüfen: nachher', prep_v, p)
    new_v = core_iou(prep_v, p)
    print('\nNeue Werte:', {k: round(v, 3) for k, v in asdict(p).items()})
    better = new_v >= old_v + MIN_GAIN and s_new['covered_pct'] >= TARGET_COVER - 10
    print('Besser an den Prüf-Bränden:', 'ja' if better else 'NEIN, wird nicht gespeichert')
    if save and better:
        with open(PARAMS_FILE, 'w', encoding='utf-8') as f:
            json.dump({k: round(v, 4) for k, v in asdict(p).items()}, f, indent=1)
        print('Gespeichert:', PARAMS_FILE)
    if summary:
        print('Durchschnitt:', write_summary(prep_v, wind, p if better and save else PARAMS))
    return p, better


if __name__ == '__main__':
    args = sys.argv[1:]
    main(args[args.index('--wind') + 1] if '--wind' in args else 'best_match', '--save' in args, summary='--summary' in args)
