# Stellt den Tempo-Faktor der möglichen Zone so ein, dass die meisten kleinen und großen Brände fast ganz darin liegen, und schreibt die Dateien.
import json
import os
import sys

import numpy as np
from shapely.ops import unary_union

from app.models import zone_scale
from app.models.fire_spread import PARAMS, band, zones
from app.validation import benchmark, calibrate, compare_models
from app.validation.metrics import compare

LARGE = os.path.join(os.path.dirname(benchmark.FILE), 'benchmark_large.json')
SUMMARY_FILE = os.path.join(os.path.dirname(benchmark.FILE), 'benchmark_summary.json')
GRID = np.geomspace(1.0, 10.0, 24)
# So viele Brände sollen mindestens COVER % ihrer Fläche in der möglichen Zone haben
SHARE = 0.85
COVER = 80


# Anteil gut gedeckter Brände je Faktor
def shares(prep, grid=GRID):
    out = np.zeros(len(grid))
    for i, m in enumerate(grid):
        ok = 0
        for f in prep:
            z = unary_union([band(c, f['winds'], f['hours'], m, PARAMS)[1] for c in f['clusters']])
            ok += compare(f['real'], z)['covered_pct'] >= COVER
        out[i] = ok / len(prep)
    return out


# Kleinster Faktor, der reicht
def pick(prep, share=SHARE, grid=GRID):
    ok = np.flatnonzero(shares(prep, grid) >= share)
    return round(float(grid[ok[0] if len(ok) else -1]), 2)


def main(wind='best_match', save=False):
    small = [f for f in benchmark.load() if wind in f['winds']]
    large = [f for f in benchmark.load(LARGE) if wind in f['winds']] if os.path.exists(LARGE) else []
    prep = calibrate.prepare(small + large, wind)
    factor = pick(prep)
    print(f'{len(small)} kleine und {len(large)} große Brände, Faktor für "möglich": {factor}')
    if save:
        with open(zone_scale.FILE, 'w', encoding='utf-8') as f:
            json.dump({'likely': 1.0, 'possible': factor}, f, indent=1)
        # Durchschnitt: kleine Prüf-Brände und alle großen
        test = calibrate.prepare(calibrate.split(small)[1] + large, wind)
        s = compare_models.score(test, lambda f: compare_models._union(f, lambda c: zones(c, f['winds'], f['hours'], 1.0)))
        summary = {'n': len(test), 'wind': wind, 'covered_pct': round(s['möglich']['gedeckt'], 1),
                   'unburnt_pct': round(s['möglich']['nicht_verbrannt'], 1), 'iou_pct': round(s['möglich']['iou'], 1)}
        with open(SUMMARY_FILE, 'w', encoding='utf-8') as f:
            json.dump(summary, f, indent=1)
        print('Gespeichert:', zone_scale.FILE, summary)
    return factor


if __name__ == '__main__':
    main(save='--save' in sys.argv[1:])
