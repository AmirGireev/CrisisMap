# Vergleicht das alte und das jetzige Modell an einer Brand-Datei und zeigt Treffer und Überschuss (Median).
import statistics
import sys

from shapely.ops import unary_union

from app.models import fire_spread
from app.validation import benchmark, calibrate
from app.validation.metrics import compare

COVER = 80


def _union(f, fn):
    zs = [fn(c) for c in f['clusters']]
    return unary_union([z[0] for z in zs]), unary_union([z[1] for z in zs])


# Jedes Modell liefert (wahrscheinlich, möglich)
def models():
    base = fire_spread.Params()
    return {
        'alt (Grundwerte)': lambda f: _union(f, lambda c: fire_spread.band(c, f['winds'], f['hours'], 1.0, base)),
        'jetzt (live)': lambda f: _union(f, lambda c: fire_spread.zones(c, f['winds'], f['hours'], 1.0)),
    }


def score(prep, fn):
    rows = []
    for f in prep:
        core, poss = fn(f)
        rows.append((compare(f['real'], core), compare(f['real'], unary_union([core, poss]))))
    out = {}
    for i, name in enumerate(('wahrscheinlich', 'möglich')):
        col = [r[i] for r in rows]
        out[name] = {'gedeckt': statistics.median(c['covered_pct'] for c in col),
                     'nicht_verbrannt': statistics.median(c['unburnt_pct'] for c in col),
                     'iou': statistics.median(c['iou_pct'] for c in col),
                     'mal_brand': statistics.median(c['estimate_km2'] / c['real_km2'] for c in col if c['real_km2']),
                     'ab80': 100 * sum(c['covered_pct'] >= COVER for c in col) / len(col)}
    return out


def main(path, wind='best_match', only_test=False):
    fires = [f for f in benchmark.load(path) if wind in f['winds']]
    if only_test:
        fires = calibrate.split(fires)[1]
    prep = calibrate.prepare(fires, wind)
    print(f'{len(prep)} Brände, Median')
    print(f"{'Modell':<20}{'Zone':<16}{'gedeckt %':>10}{'ab 80 %':>9}{'nicht verbrannt %':>19}{'Zone = x Brand':>16}")
    for name, fn in models().items():
        for zone, v in score(prep, fn).items():
            print(f"{name:<20}{zone:<16}{v['gedeckt']:>10.0f}{v['ab80']:>9.0f}{v['nicht_verbrannt']:>19.1f}{v['mal_brand']:>16.1f}")


if __name__ == '__main__':
    args = sys.argv[1:]
    main(args[0] if args and not args[0].startswith('--') else benchmark.FILE, only_test='--test' in args)
