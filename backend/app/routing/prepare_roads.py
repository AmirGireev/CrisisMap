# Einmaliges Skript: lädt Straßen und Orte Portugals von Overpass und speichert sie als kleine Dateien.
import json
import math
import os
import sys
import time

import httpx
import numpy as np

from app.region import BBOX_LAND, in_land
from app.routing import graph, places

SERVERS = [os.environ.get('OVERPASS_URL') or 'https://overpass-api.de/api',
           'https://overpass.private.coffee/api']
MAIN = 'motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|secondary_link|tertiary|tertiary_link'
SMALL = 'unclassified|residential|living_street'
NEAR_PLACE_M = 2000
OPEN = '["access"!~"^(private|no)$"]'
# Standard-Tempo in km/h, wenn kein Tempolimit eingetragen ist
SPEED = {'motorway': 100, 'trunk': 90, 'primary': 70, 'secondary': 60, 'tertiary': 50,
         'unclassified': 40, 'residential': 30, 'living_street': 10}


def speed_kmh(tags):
    base = tags.get('highway', '').replace('_link', '')
    raw = str(tags.get('maxspeed', '')).strip().lower()
    try:
        v = float(raw.split()[0])
        if 'mph' in raw:
            v *= 1.609
        if 5 <= v <= 140:
            return v
    except (ValueError, IndexError):
        pass
    return SPEED.get(base, 30)


def direction(tags):
    # 1 = nur vorwärts, -1 = nur rückwärts, 0 = beide Richtungen
    o = str(tags.get('oneway', '')).lower()
    if o in ('yes', 'true', '1'):
        return 1
    if o == '-1':
        return -1
    if o == 'no':
        return 0
    if tags.get('junction') == 'roundabout' or tags.get('highway') in ('motorway', 'motorway_link'):
        return 1
    return 0


def meters(a, b):
    return graph.km_between(a[0], a[1], b[0], b[1]) * 1000


def build_arrays(elements):
    # Aus Overpass-Wegen Knoten und Kanten mit Fahrzeit bauen, kaputte Wege werden übersprungen
    index, nid, xy, u, v, t = {}, [], [], [], [], []

    def node(i, lon, lat):
        if i not in index:
            index[i] = len(nid)
            nid.append(i)
            xy.append((lon, lat))
        return index[i]

    for el in elements:
        try:
            if el.get('type') != 'way':
                continue
            tags = el.get('tags', {})
            ids, geo = el['nodes'], el['geometry']
            if len(ids) != len(geo) or len(ids) < 2:
                continue
            ms = speed_kmh(tags) / 3.6
            d = direction(tags)
            pts = [(float(g['lon']), float(g['lat'])) for g in geo]
            for k in range(len(ids) - 1):
                a = node(int(ids[k]), *pts[k])
                b = node(int(ids[k + 1]), *pts[k + 1])
                sec = meters(pts[k], pts[k + 1]) / ms
                if d >= 0:
                    u.append(a), v.append(b), t.append(sec)
                if d <= 0:
                    u.append(b), v.append(a), t.append(sec)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return {'nid': np.array(nid, dtype=np.int64), 'xy': np.array(xy, dtype=np.float32).reshape(-1, 2),
            'u': np.array(u, dtype=np.int32), 'v': np.array(v, dtype=np.int32),
            't': np.array(t, dtype=np.float32)}


def save_tile(t, arrays):
    os.makedirs(graph.ROADS_DIR, exist_ok=True)
    path = graph.tile_path(t)
    tmp = path[:-len('.npz')] + '.tmp.npz'
    np.savez_compressed(tmp, **arrays)
    os.replace(tmp, path)


def overpass(query, timeout=300):
    last = None
    for base in dict.fromkeys(SERVERS):
        try:
            r = httpx.post(base + '/interpreter', data={'data': query},
                           headers={'User-Agent': 'CrisisMap/0.1'}, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            last = e
            print('  Overpass-Fehler bei', base, '-', type(last).__name__, flush=True)
    raise RuntimeError('Kein Overpass-Server erreichbar')


def tile_query(t):
    w, s, e, n = graph.tile_bbox(t, 0.01)
    pw, ps, pe, pn = graph.tile_bbox(t, 0.04)
    return (f'[out:json][timeout:240];'
            f'node["place"~"^(city|town|village|hamlet)$"]({ps},{pw},{pn},{pe})->.pl;'
            f'(way["highway"~"^({MAIN})$"]{OPEN}({s},{w},{n},{e});'
            f'way["highway"~"^({SMALL})$"]{OPEN}(around.pl:{NEAR_PLACE_M})({s},{w},{n},{e}););'
            f'out body geom;')


def build_tile(t):
    arrays = build_arrays(overpass(tile_query(t))['elements'])
    save_tile(t, arrays)
    return len(arrays['u'])


def fetch_places():
    w, s, e, n = BBOX_LAND
    q = ('[out:json][timeout:120];node[place~"^(city|town|village|hamlet)$"]'
         f'({s},{w},{n},{e});out;')
    out = []
    for el in overpass(q)['elements']:
        try:
            lat, lon = float(el['lat']), float(el['lon'])
        except (KeyError, TypeError, ValueError):
            continue
        if in_land(lat, lon):
            out.append({'name': str(el.get('tags', {}).get('name', '?'))[:100], 'lon': lon, 'lat': lat})
    return out


def run(near=None):
    if not os.path.exists(places.PLACES_FILE):
        print('Lade Orte ...', flush=True)
        found = fetch_places()
        os.makedirs(os.path.dirname(places.PLACES_FILE), exist_ok=True)
        with open(places.PLACES_FILE, 'w', encoding='utf-8') as f:
            json.dump(found, f, ensure_ascii=False)
        print(f'Orte gespeichert: {len(found)}', flush=True)
    wanted = graph.tiles_for((near[0], near[1], near[0], near[1])) if near else sorted(graph.land_tiles())
    todo = [t for t in wanted if not os.path.exists(graph.tile_path(t))]
    print(f'Kacheln gesamt: {len(wanted)}, noch zu laden: {len(todo)}', flush=True)
    failed = 0
    for i, t in enumerate(todo, 1):
        start = time.time()
        try:
            n = build_tile(t)
            print(f'[{i}/{len(todo)}] Kachel {t}: {n} Straßenstücke, {time.time() - start:.0f} s', flush=True)
        except Exception as e:
            failed += 1
            print(f'[{i}/{len(todo)}] Kachel {t} Fehler: {type(e).__name__} {e}', flush=True)
        time.sleep(1)
    print('Fertig.' if not failed else f'Fertig, aber {failed} Kacheln fehlen. Skript einfach nochmal starten.')
    return failed


if __name__ == '__main__':
    # Ohne Angabe ganz Portugal, mit "--near BREITE LÄNGE" nur der Ausschnitt um einen Punkt (zum Testen)
    if len(sys.argv) == 4 and sys.argv[1] == '--near':
        sys.exit(1 if run((float(sys.argv[3]), float(sys.argv[2]))) else 0)
    sys.exit(1 if run() else 0)
