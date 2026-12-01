# Macht aus dem großen EEA-Download der Natura-2000-Gebiete eine kleine Datei nur für Festland-Portugal.
import json
import os
import sys

from shapely import make_valid
from shapely.geometry import mapping

from app import region
from app.protected import natura
from app.region import BBOX_LAND

MIN_LAND_SHARE = 0.5  # weniger Landanteil als das = Meeresgebiet
COAST_MARGIN = 0.02  # Grad, Spielraum, weil die Küstenlinie grob ist


def convert(src, dst=natura.FILE):
    import geopandas as gpd
    g = gpd.read_file(src).to_crs(4326)
    col = {c.upper(): c for c in g.columns}
    # Die EEA-Datei und die ICNF-Datei nennen die Felder etwas anders
    for want, other in (('SITECODE', 'SITE_CODE'), ('SITENAME', 'SITE_NAME'), ('SITETYPE', 'TIPO')):
        if want not in col and other in col:
            col[want] = col[other]
    g = g[g[col['SITECODE']].astype(str).str.startswith('PT')]
    # Reine Meeresgebiete raus, sofern die Datei ein Meeres-Feld hat
    for name, c in col.items():
        if 'MARINE' in name and g[c].dtype.kind in 'fi':
            g = g[g[c].fillna(0) < 99]
    w, s, e, n = BBOX_LAND
    g = g.cx[w:e, s:n]
    # Gebiete, die fast nur im Meer liegen, fallen weg, bei den anderen wird das Meer abgeschnitten
    land = make_valid(region.land_geometry())
    g = g.assign(geometry=g.geometry.make_valid())
    g = g[g.geometry.intersection(land).area / g.geometry.area >= MIN_LAND_SHARE]
    g = g.assign(geometry=g.geometry.intersection(land.buffer(COAST_MARGIN)).simplify(0.001))
    g = g[~g.geometry.is_empty]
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
