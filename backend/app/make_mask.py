# Schreibt die blaue Abdeck-Fläche (Welt ohne Portugal) als Datei für das Frontend.
import json
import os

from app import region

OUT = os.path.join(os.path.dirname(__file__), '..', '..', 'frontend', 'public',
                   'portugal-mask.geojson')


def _round(c):
    if isinstance(c, (list, tuple)):
        return [_round(x) for x in c]
    return round(c, 5)


def build():
    f = region.mask_geojson()
    g = f['geometry']
    return {'type': 'Feature', 'properties': {},
            'geometry': {'type': g['type'], 'coordinates': _round(g['coordinates'])}}


def write(path=OUT):
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(build(), fh, separators=(',', ':'))
    return path


if __name__ == '__main__':
    print('Geschrieben:', os.path.abspath(write()))
