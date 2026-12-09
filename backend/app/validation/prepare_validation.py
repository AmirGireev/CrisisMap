# Wählt aus den kleinen und großen Test-Bränden je drei typische aus und schreibt die Prüf-Datei für den Accuracy check (ohne Internet).
import json
import os
import sys

from app.validation import benchmark, calibrate, metrics

LARGE = os.path.join(os.path.dirname(benchmark.FILE), 'benchmark_large.json')
WIND = 'best_match'
# Kleine, mittlere, große Fläche je Gruppe
QUANTILES = (0.2, 0.5, 0.8)


# Typische Brände nach Fläche, nicht nach Ergebnis
def pick(fires, quantiles=QUANTILES):
    # Ohne 2017
    ordered = sorted((f for f in fires if f.get('year') != 2017), key=lambda f: f['area_km2'])
    return [ordered[min(int(q * len(ordered)), len(ordered) - 1)] for q in quantiles]


def convert(small_path=benchmark.FILE, large_path=LARGE, dst=metrics.FILE):
    small = [f for f in benchmark.load(small_path) if WIND in f['winds']]
    # Nur Prüf-Brände (nicht zum Einstellen genutzt)
    chosen = pick(calibrate.split(small)[1])
    if os.path.exists(large_path):
        chosen += pick([f for f in benchmark.load(large_path) if WIND in f['winds']])
    out = [metrics.build_fire_case(f, WIND) for f in chosen]
    for c in out:
        print(c['name'], c['covered_pct'], '% gedeckt,', c['unburnt_pct'], '% nicht verbrannt')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, 'w', encoding='utf-8') as f:
        json.dump({'cases': out}, f, separators=(',', ':'))
    return out


if __name__ == '__main__':
    convert()
    sys.exit(0)
