# Holt Ortschaften aus OpenStreetMap und prüft, ob ihr Ausweg vor dem Feuer noch offen ist.
import functools
import json
import os
import time

import httpx
from shapely.geometry import Point

from app.region import BBOX_LAND, in_land
from app.routing import graph

PLACES_FILE = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'places.json')
FALLBACK = ['https://overpass.private.coffee/api']  # falls der erste Server überlastet ist
PLACE_CUTOFF = 2 * 3600  # Orte: weiter als 2 Stunden bis in Sicherheit zählt als abgeschnitten
MAX_PLACES = 30
MAX_TILES = 30  # bei vielen Bränden nur die größten Bereiche prüfen  # Rechenzeit: nur die Orte, die der Zone am nächsten liegen
TIGHT_MIN = 30  # weniger Puffer als das heißt "knapp"


def fetch_places():
    w, s, e, n = BBOX_LAND
    q = ('[out:json][timeout:90];node[place~"^(city|town|village|hamlet)$"]'
         f'({s},{w},{n},{e});out;')
    r = None
    for base in dict.fromkeys([graph.OVERPASS, *FALLBACK]):
        try:
            r = httpx.post(base + '/interpreter', data={'data': q},
                           headers={'User-Agent': 'CrisisMap/0.1'}, timeout=120)
            r.raise_for_status()
            break
        except httpx.HTTPError as e:
            print('Overpass-Fehler bei', base, '-', type(e).__name__)
            r = None
    if r is None:
        raise RuntimeError('Kein Overpass-Server erreichbar')
    out = []
    for el in r.json()['elements']:
        try:
            lat, lon = float(el['lat']), float(el['lon'])
        except (KeyError, TypeError, ValueError):
            continue
        if in_land(lat, lon):
            out.append({'name': el.get('tags', {}).get('name', '?'), 'lon': lon, 'lat': lat})
    return out


@functools.lru_cache(maxsize=1)
def get_places():
    if os.path.exists(PLACES_FILE):
        with open(PLACES_FILE, encoding='utf-8') as f:
            return json.load(f)
    places = fetch_places()
    with open(PLACES_FILE, 'w', encoding='utf-8') as f:
        json.dump(places, f, ensure_ascii=False)
    return places


def status(r):
    state = r['state']
    if state == 'dead_end':
        return 'dead_end'
    if state in ('no_roads', 'preparing', 'no_fire'):
        return 'unknown'
    if state == 'ok' and r['slack_min'] is not None and r['slack_min'] < TIGHT_MIN:
        return 'tight'
    return 'ok'


_cache = {}
TTL = 600  # Ergebnis 10 Minuten merken, die Berechnung ist aufwendig


def check_places(zones):
    # Bewertet für jede Abfahrtszeit h, als wäre "jetzt" = h
    if not zones:
        return {'state': 'no_fire', 'places': []}
    key = tuple((h, hash(zones[h].wkb)) for h in sorted(zones))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    result = _check(zones)
    if result['state'] == 'ok':
        _cache.clear()
        _cache[key] = (time.time(), result)
    return result


def _check(zones):
    danger = zones[max(zones)]
    now = zones[min(zones)]
    parts = sorted(graph.parts_of(danger), key=lambda p: -p.area)
    # Jeder Brandbereich hat seine eigenen Kacheln, insgesamt höchstens MAX_TILES
    tile_sets, total = [], 0
    for part in parts:
        ts = graph.tiles_for(part.bounds)
        if total + len(ts) > MAX_TILES and tile_sets:
            break
        tile_sets.append((part, ts))
        total += len(ts)
    all_tiles = list(dict.fromkeys(t for _, ts in tile_sets for t in ts))
    missing = graph.request_tiles(all_tiles)
    if missing:
        return {'state': 'preparing', 'ready': len(all_tiles) - len(missing),
                'total': len(all_tiles), 'places': []}
    cand = []
    for part, ts in tile_sets:
        # Nur Orte bis ca. 10 km um die Zone, ihre Straßen liegen noch in den Kacheln
        near = part.buffer(0.1)
        for p in get_places():
            if near.contains(Point(p['lon'], p['lat'])):
                cand.append((now.distance(Point(p['lon'], p['lat'])), p, ts))
    cand.sort(key=lambda c: c[0])
    out, seen = [], set()
    for _, p, ts in cand:
        if len(out) >= MAX_PLACES:
            break
        if (p['lon'], p['lat'], p['name']) in seen:
            continue
        seen.add((p['lon'], p['lat'], p['name']))
        by_h = {}
        for h in sorted(zones):
            rel = {k - h: v for k, v in zones.items() if k >= h}
            by_h[h] = status(graph.escape_route((p['lon'], p['lat']), rel, ts, PLACE_CUTOFF))
        ok_hours = [h for h, st in by_h.items() if st == 'ok']
        out.append({**p, 'status_now': by_h[min(zones)], 'by_hour': by_h,
                    'latest_departure_h': max(ok_hours) if ok_hours else None})
    return {'state': 'ok', 'places': out}
