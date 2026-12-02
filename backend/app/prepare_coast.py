# Lädt einmal die Meeresflächen aus den Kartenkacheln und speichert das offene Meer als Datei für die Karten-Abdeckung.
import gzip
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor

import requests
from shapely.geometry import MultiPolygon, Polygon, box, mapping
from shapely.ops import unary_union

OUT = os.path.join(os.path.dirname(__file__), '..', 'data', 'portugal_sea.geojson')
AREA = (-10.4, 36.7, -6.1, 42.25)
FIRST_ZOOM = 8
LAST_ZOOM = 11
OPEN_RADIUS = 0.012
EXTENT = 4096
HEADERS = {'User-Agent': 'CrisisMap-prepare-coast'}


def _varint(buf, i):
    shift = result = 0
    while True:
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def _fields(buf):
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        field, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(buf, i)
        elif wire == 2:
            size, i = _varint(buf, i)
            value = buf[i:i + size]
            i += size
        elif wire == 1:
            value = buf[i:i + 8]
            i += 8
        elif wire == 5:
            value = buf[i:i + 4]
            i += 4
        else:
            raise ValueError('wire type')
        yield field, value


def _rings(geometry):
    rings, ring, x, y, i = [], [], 0, 0, 0
    while i < len(geometry):
        cmd, i = _varint(geometry, i)
        op, count = cmd & 7, cmd >> 3
        if op == 7:
            if len(ring) >= 3:
                rings.append(ring)
            ring = []
            continue
        for _ in range(count):
            dx, i = _varint(geometry, i)
            dy, i = _varint(geometry, i)
            x += (dx >> 1) ^ -(dx & 1)
            y += (dy >> 1) ^ -(dy & 1)
            ring.append((x, y))
    return rings


def _area(ring):
    return sum(ring[k][0] * ring[(k + 1) % len(ring)][1] - ring[(k + 1) % len(ring)][0] * ring[k][1]
               for k in range(len(ring))) / 2


def _polygons(rings):
    polys = []
    for ring in rings:
        if _area(ring) > 0 or not polys:
            polys.append([ring, []])
        else:
            polys[-1][1].append(ring)
    return [Polygon(p[0], p[1]).buffer(0) for p in polys]


def ocean_polygons(data):
    if data[:2] == b'\x1f\x8b':
        data = gzip.decompress(data)
    found = []
    for field, layer in _fields(data):
        if field != 3:
            continue
        name, keys, values, features = '', [], [], []
        for f, v in _fields(layer):
            if f == 1:
                name = v.decode()
            elif f == 2:
                features.append(v)
            elif f == 3:
                keys.append(v.decode())
            elif f == 4:
                values.append(next((x for _, x in _fields(v)), None))
        if name != 'water':
            continue
        for feature in features:
            tags, geometry, kind = [], b'', 0
            for f, v in _fields(feature):
                if f == 2:
                    j, tags = 0, []
                    while j < len(v):
                        n, j = _varint(v, j)
                        tags.append(n)
                elif f == 3:
                    kind = v
                elif f == 4:
                    geometry = v
            props = {keys[tags[k]]: values[tags[k + 1]] for k in range(0, len(tags), 2)}
            cls = props.get('class')
            if kind == 3 and isinstance(cls, bytes) and cls.decode() == 'ocean':
                found += _polygons(_rings(geometry))
    return found


def _lnglat(z, x, y):
    def conv(px, py):
        lng = (x + px / EXTENT) / 2 ** z * 360 - 180
        lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + py / EXTENT) / 2 ** z))))
        return lng, lat
    return conv


def _tile_box(z, x, y):
    conv = _lnglat(z, x, y)
    (w, n), (e, s) = conv(0, 0), conv(EXTENT, EXTENT)
    return box(w, s, e, n)


def _tile_range(z):
    n = 2 ** z

    def tx(lng):
        return int((lng + 180) / 360 * n)

    def ty(lat):
        return int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return range(tx(AREA[0]), tx(AREA[2]) + 1), range(ty(AREA[3]), ty(AREA[1]) + 1)


def _fetch(url, z, x, y):
    for _ in range(3):
        try:
            r = requests.get(url.format(z=z, x=x, y=y), headers=HEADERS, timeout=30)
            if r.status_code in (204, 404):
                return b''
            r.raise_for_status()
            return r.content
        except requests.RequestException:
            continue
    raise RuntimeError(f'Kachel {z}/{x}/{y} nicht ladbar')


def _inspect(url, tile):
    z, x, y = tile
    data = _fetch(url, z, x, y)
    polys = ocean_polygons(data) if data else []
    if not polys:
        return tile, 'none', []
    full = unary_union(polys).intersection(box(0, 0, EXTENT, EXTENT)).area >= EXTENT * EXTENT * 0.9999
    return tile, 'full' if full else 'mixed', polys


def build():
    url = requests.get('https://tiles.openfreemap.org/planet', headers=HEADERS, timeout=30).json()['tiles'][0]
    xs, ys = _tile_range(FIRST_ZOOM)
    todo = [(FIRST_ZOOM, x, y) for x in xs for y in ys]
    parts, total = [], 0
    with ThreadPoolExecutor(8) as pool:
        while todo:
            nxt = []
            for tile, kind, polys in pool.map(lambda t: _inspect(url, t), todo):
                total += 1
                z, x, y = tile
                if kind == 'full':
                    parts.append(_tile_box(z, x, y))
                elif kind == 'mixed' and z == LAST_ZOOM:
                    conv = _lnglat(z, x, y)
                    for p in polys:
                        parts.append(Polygon([conv(*c) for c in p.exterior.coords],
                                             [[conv(*c) for c in h.coords] for h in p.interiors]).buffer(0))
                elif kind == 'mixed':
                    nxt += [(z + 1, 2 * x + dx, 2 * y + dy) for dx in (0, 1) for dy in (0, 1)]
            print(f'Ebene fertig, {total} Kacheln', flush=True)
            todo = nxt
    sea = unary_union(parts).intersection(box(*AREA))
    opened = sea.buffer(-OPEN_RADIUS).buffer(OPEN_RADIUS)
    pieces = list(opened.geoms) if isinstance(opened, MultiPolygon) else [opened]
    main = max(pieces, key=lambda p: p.area)
    dark = sea.intersection(main.buffer(OPEN_RADIUS * 1.05)).simplify(0.0001)
    return dark


def _round(c):
    return [_round(x) for x in c] if isinstance(c, (list, tuple)) else round(c, 5)


def write():
    dark = build()
    feature = {'type': 'Feature', 'properties': {},
               'geometry': {'type': dark.geom_type, 'coordinates': _round(mapping(dark)['coordinates'])}}
    with open(OUT, 'w', encoding='utf-8') as fh:
        json.dump({'type': 'FeatureCollection', 'features': [feature]}, fh, separators=(',', ':'))
    print('Geschrieben:', os.path.abspath(OUT), os.path.getsize(OUT) // 1024, 'KB')


if __name__ == '__main__':
    write()
