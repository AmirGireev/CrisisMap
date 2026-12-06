# Liest die Ortsliste und prüft, ob der Ausweg jedes Ortes vor dem Feuer noch offen ist.
import functools
import json
import math
import os
import threading
from datetime import timedelta

import numpy as np
from shapely.geometry import Point

from app import db
from app.routing import graph

PLACES_FILE = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'places.json')
PLACE_CUTOFF = 2 * 3600
DEPARTURES = (0, 3, 6)
MAX_PLACES = 30
MAX_TILES = 60
TIGHT_MIN = 30
_check_lock = threading.Lock()


@functools.lru_cache(maxsize=1)
def _read(mtime):
    with open(PLACES_FILE, encoding='utf-8') as f:
        raw = json.load(f)
    out = []
    for p in raw:
        try:
            out.append({'name': str(p['name'])[:100], 'lon': float(p['lon']), 'lat': float(p['lat'])})
        except (KeyError, TypeError, ValueError):
            continue
    return out


@functools.lru_cache(maxsize=1)
def _coords(mtime):
    places = _read(mtime)
    return np.array([[p['lon'], p['lat']] for p in places]), [p['name'] for p in places]


def nearest_place(lat, lon):
    try:
        xy, names = _coords(os.path.getmtime(PLACES_FILE))
    except (OSError, ValueError):
        return None
    if not names:
        return None
    km = 111.2 * np.hypot((xy[:, 0] - lon) * math.cos(math.radians(lat)), xy[:, 1] - lat)
    i = int(np.argmin(km))
    return {'name': names[i], 'km': round(float(km[i]), 1)}


def nearby(lat, lon, limit=60):
    try:
        xy, names = _coords(os.path.getmtime(PLACES_FILE))
    except (OSError, ValueError):
        return []
    if not names:
        return []
    km = 111.2 * np.hypot((xy[:, 0] - lon) * math.cos(math.radians(lat)), xy[:, 1] - lat)
    return [{'name': names[i], 'lon': float(xy[i, 0]), 'lat': float(xy[i, 1]), 'km': float(km[i])}
            for i in np.argsort(km)[:limit]]


def get_places():
    try:
        return _read(os.path.getmtime(PLACES_FILE))
    except (OSError, ValueError):
        return []


def status(r):
    state = r['state']
    if state == 'dead_end':
        return 'dead_end'
    if state in ('no_roads', 'unavailable', 'no_fire'):
        return 'unknown'
    if state == 'ok' and r['slack_min'] is not None and r['slack_min'] < TIGHT_MIN:
        return 'tight'
    return 'ok'


def level(status_now, latest):
    # Stufe bestimmen
    if status_now == 'unknown':
        return 'unknown'
    if status_now == 'dead_end' or latest is None or latest < 3:
        return 'red'
    if status_now == 'tight' or latest < max(DEPARTURES):
        return 'orange'
    return 'green'


def _key(p):
    return p['lon'], p['lat'], p['name']


def _sections(danger):
    sections, total = [], 0
    for part in sorted(graph.parts_of(danger), key=lambda p: -p.area):
        tiles = graph.tiles_for(part.bounds)
        if total + len(tiles) > MAX_TILES and sections:
            break
        sections.append((part, tiles))
        total += len(tiles)
    return sections


def _nearest(sections, first, all_places):
    # Orte auswählen
    cand = []
    for i, (part, _) in enumerate(sections):
        near = part.buffer(0.1)
        for p in all_places:
            pt = Point(p['lon'], p['lat'])
            if near.contains(pt):
                cand.append((first.distance(pt), p, i))
    cand.sort(key=lambda c: c[0])
    chosen, seen = [], set()
    for _, p, i in cand:
        if len(chosen) >= MAX_PLACES:
            break
        if _key(p) not in seen:
            seen.add(_key(p))
            chosen.append((p, i))
    return chosen


def _rate(p, by_h, now):
    ok_hours = [h for h, st in by_h.items() if st == 'ok']
    latest = max(ok_hours) if ok_hours else None
    now_status = by_h[min(by_h)]
    leave_by = db.iso(now + timedelta(hours=latest)) if latest is not None else None
    return {**p, 'status_now': now_status, 'by_hour': by_h, 'latest_departure_h': latest,
            'level': level(now_status, latest), 'leave_by': leave_by}


def check_places(zones, now=None, max_places=None):
    if not zones:
        return {'state': 'no_fire', 'places': []}
    sections = _sections(zones[max(zones)])
    if any(graph.missing_tiles(tiles) for _, tiles in sections) or not get_places():
        return {'state': 'unavailable', 'places': []}
    chosen = _nearest(sections, zones[min(zones)], get_places())[:max_places or MAX_PLACES]
    now = now or db.now()
    results = {}
    # Prüf-Sperre
    with _check_lock, graph.zone_cache():
        for i, (_, tiles) in enumerate(sections):
            mine = [p for p, j in chosen if j == i]
            by_h = {_key(p): {} for p in mine}
            for h in DEPARTURES:
                if h not in zones:
                    continue
                rel = {k - h: v for k, v in zones.items() if k >= h}
                for p in mine:
                    by_h[_key(p)][h] = status(graph.escape_route((p['lon'], p['lat']), rel, tiles, PLACE_CUTOFF))
            for p in mine:
                results[_key(p)] = _rate(p, by_h[_key(p)], now)
    return {'state': 'ok', 'places': [results[_key(p)] for p, _ in chosen]}
