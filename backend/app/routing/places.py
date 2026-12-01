# Liest die Ortsliste und prüft, ob der Ausweg jedes Ortes vor dem Feuer noch offen ist.
import functools
import json
import os
from datetime import timedelta

from shapely.geometry import Point

from app import db
from app.routing import graph

PLACES_FILE = os.path.join(os.path.dirname(__file__), '..', '..', 'data', 'places.json')
PLACE_CUTOFF = 2 * 3600  # Orte: weiter als 2 Stunden bis in Sicherheit zählt als abgeschnitten
DEPARTURES = (0, 3, 6)  # Abfahrt jetzt, in 3 und in 6 Stunden
MAX_PLACES = 30  # Rechenzeit: nur die Orte, die der Zone am nächsten liegen
MAX_TILES = 60  # bei vielen Bränden nur die größten Bereiche prüfen
TIGHT_MIN = 30  # weniger Puffer als das heißt "knapp"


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


def get_places():
    # Die Datei wird vom Skript prepare_roads gemacht, die App liest sie nur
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
    # Rot: schon abgeschnitten oder weniger als 3 Std. Zeit. Orange: knapp oder bald. Grün: offen.
    if status_now == 'unknown':
        return 'unknown'
    if status_now == 'dead_end' or latest is None or latest < 3:
        return 'red'
    if status_now == 'tight' or latest < max(DEPARTURES):
        return 'orange'
    return 'green'


def check_places(zones, now=None):
    # Bewertet für jede Abfahrtszeit h, als wäre "jetzt" = h
    if not zones:
        return {'state': 'no_fire', 'places': []}
    danger = zones[max(zones)]
    first = zones[min(zones)]
    parts = sorted(graph.parts_of(danger), key=lambda p: -p.area)
    # Jeder Brandbereich hat seinen eigenen Ausschnitt, insgesamt höchstens MAX_TILES
    sections, total = [], 0
    for part in parts:
        ts = graph.tiles_for(part.bounds)
        if total + len(ts) > MAX_TILES and sections:
            break
        sections.append((part, ts))
        total += len(ts)
    if any(graph.missing_tiles(ts) for _, ts in sections) or not get_places():
        return {'state': 'unavailable', 'places': []}
    cand = []
    for i, (part, ts) in enumerate(sections):
        # Nur Orte bis ca. 10 km um die Zone
        near = part.buffer(0.1)
        for p in get_places():
            pt = Point(p['lon'], p['lat'])
            if near.contains(pt):
                cand.append((first.distance(pt), p, i))
    cand.sort(key=lambda c: c[0])
    chosen, seen = [], set()
    for dist, p, i in cand:
        if len(chosen) >= MAX_PLACES:
            break
        key = (p['lon'], p['lat'], p['name'])
        if key not in seen:
            seen.add(key)
            chosen.append((dist, p, i))
    now = now or db.now()
    results = {}
    for dist, p, i in sorted(chosen, key=lambda c: c[2]):  # pro Ausschnitt, damit der Speicher greift
        ts = sections[i][1]
        by_h = {}
        for h in DEPARTURES:
            if h not in zones:
                continue
            rel = {k - h: v for k, v in zones.items() if k >= h}
            by_h[h] = status(graph.escape_route((p['lon'], p['lat']), rel, ts, PLACE_CUTOFF))
        ok_hours = [h for h, st in by_h.items() if st == 'ok']
        latest = max(ok_hours) if ok_hours else None
        now_status = by_h[min(by_h)]
        results[(p['lon'], p['lat'], p['name'])] = {
            **p, 'status_now': now_status, 'by_hour': by_h, 'latest_departure_h': latest,
            'level': level(now_status, latest),
            'leave_by': db.iso(now + timedelta(hours=latest)) if latest is not None else None}
    out = [results[(p['lon'], p['lat'], p['name'])] for _, p, _ in chosen]
    return {'state': 'ok', 'places': out}
