# Schreibt die Karten-Dateien (blaue Abdeck-Fläche und Portugal-Fläche) für das Frontend.
import json
import os

from app import region

PUBLIC = os.path.join(os.path.dirname(__file__), '..', '..', 'frontend', 'public')
OUT = os.path.join(PUBLIC, 'portugal-mask.geojson')
OUT_AREA = os.path.join(PUBLIC, 'portugal-area.geojson')
OUT_COAST = os.path.join(PUBLIC, 'portugal-coast.geojson')


def _round(c):
    if isinstance(c, (list, tuple)):
        return [_round(x) for x in c]
    return round(c, 5)


def _feature(f):
    g = f['geometry']
    return {'type': 'Feature', 'properties': {},
            'geometry': {'type': g['type'], 'coordinates': _round(g['coordinates'])}}


def build():
    return _feature(region.mask_geojson())


def build_area():
    return _feature(region.area_geojson())


def build_coast():
    return {'type': 'FeatureCollection', 'features': [
        {**f, 'geometry': {'type': f['geometry']['type'], 'coordinates': _round(f['geometry']['coordinates'])}}
        for f in region.coast_features()]}


def write():
    for path, data in ((OUT, build()), (OUT_AREA, build_area()), (OUT_COAST, build_coast())):
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, separators=(',', ':'))
    return OUT, OUT_AREA, OUT_COAST


if __name__ == '__main__':
    for p in write():
        print('Geschrieben:', os.path.abspath(p))
