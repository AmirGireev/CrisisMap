# Macht aus dem großen EEA-Download der Natura-2000-Gebiete eine kleine Datei nur für Festland-Portugal.
import json
import os
import sys

from shapely.geometry import mapping

from app.protected import natura
from app.region import BBOX_LAND


def convert(src, dst=natura.FILE):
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
    code = col['SITECODE']
    name = col.get('SITENAME', code)
    kind = col.get('SITETYPE')
    feats = []
    for _, r in g.iterrows():
        props = {'SITECODE': r[code], 'SITENAME': r[name]}
        if kind:
            props['SITETYPE'] = r[kind]
        feats.append({'type': 'Feature', 'geometry': mapping(r.geometry), 'properties': props})
    with open(dst, 'w', encoding='utf-8') as f:
        json.dump({'type': 'FeatureCollection', 'features': feats}, f, ensure_ascii=False)
    return len(feats)


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('Aufruf: .venv\\Scripts\\python.exe -m app.protected.prepare_natura <Datei der EEA>')
        sys.exit(1)
    print('Gebiete in Portugal:', convert(sys.argv[1]))
    print('Geschrieben:', os.path.abspath(natura.FILE))
