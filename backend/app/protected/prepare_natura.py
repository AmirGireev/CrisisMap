# Macht aus dem großen EEA-Download der Natura-2000-Gebiete eine kleine Datei nur für Portugal.
import json
import os
import sys

from shapely.geometry import mapping

from app.region import BBOX_LAND
from app.wildlife import refuge


def convert(src, dst=refuge.FILE):
    import geopandas as gpd
    g = gpd.read_file(src).to_crs(4326)
    col = {c.upper(): c for c in g.columns}
    g = g[g[col['SITECODE']].astype(str).str.startswith('PT')]
    # Reine Meeresgebiete raus, sofern die Datei ein Meeres-Feld hat
    for name, c in col.items():
        if 'MARINE' in name and g[c].dtype.kind in 'fi':
            g = g[g[c].fillna(0) < 99]
    w, s, e, n = BBOX_LAND
    g = g.cx[w:e, s:n]
    g = g.assign(geometry=g.geometry.simplify(0.001))
    keep = [col['SITECODE'], col.get('SITENAME', col['SITECODE'])]
    feats = []
    for _, r in g.iterrows():
        feats.append({'type': 'Feature', 'geometry': mapping(r.geometry),
                      'properties': {'SITECODE': r[keep[0]], 'SITENAME': r[keep[1]]}})
    with open(dst, 'w', encoding='utf-8') as f:
        json.dump({'type': 'FeatureCollection', 'features': feats}, f, ensure_ascii=False)
    return len(feats)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('Aufruf: python -m app.wildlife.prepare_natura <Datei der EEA>')
        sys.exit(1)
    print('Gebiete in Portugal:', convert(sys.argv[1]))
    print('Geschrieben:', os.path.abspath(refuge.FILE))
