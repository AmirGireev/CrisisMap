# Holt Tier-Sichtungen von GBIF pro Rasterzelle, merkt sie sich in SQLite und bewertet Zonen.
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import httpx
from shapely.geometry import box
from shapely.geometry.polygon import orient

from app import db

URL = 'https://api.gbif.org/v1/occurrence/search'
CATS = ('CR', 'EN', 'VU')  # vom Aussterben bedroht, stark gefährdet, gefährdet
# Häufig und überall, würde sonst bei jedem Brand den höchsten Alarm auslösen
IGNORED = {'Oryctolagus cuniculus'}
TTL_DAYS = 30
MAX_FETCH = 60  # neue Zellen pro Anfrage, der Rest kommt beim nächsten Mal
WORKERS = 6


def cell_box(ix, iy):
    return box(ix / 10, iy / 10, (ix + 1) / 10, (iy + 1) / 10)


def zone_cells(poly):
    minx, miny, maxx, maxy = poly.bounds
    return [(ix, iy)
            for ix in range(math.floor(minx * 10), math.floor(maxx * 10) + 1)
            for iy in range(math.floor(miny * 10), math.floor(maxy * 10) + 1)
            if cell_box(ix, iy).intersects(poly)]


def _get(params):
    r = httpx.get(URL, params=params, timeout=60)
    r.raise_for_status()
    return r.json()


def _short(name):
    return ' '.join(name.split()[:2])


def _facet(data):
    return {c['name']: c['count'] for f in data.get('facets', []) for c in f['counts']}


def summarize(ix, iy):
    # GBIF will die Fläche gegen den Uhrzeigersinn
    base = {'geometry': orient(cell_box(ix, iy), 1.0).wkt, 'hasCoordinate': 'true',
            'hasGeospatialIssue': 'false', 'occurrenceStatus': 'PRESENT', 'country': 'PT',
            'kingdomKey': 1, 'year': '2015,2026', 'limit': 0}
    first = _get({**base, 'facet': 'iucnRedListCategory', 'facetLimit': 20})
    by_cat = _facet(first)
    species = []
    for cat in CATS:
        if not by_cat.get(cat):
            continue
        data = _get({**base, 'iucnRedListCategory': cat, 'facet': 'scientificName',
                     'facetLimit': 100})
        listed = [{'name': _short(n), 'sightings': c, 'category': cat}
                  for n, c in _facet(data).items() if _short(n) not in IGNORED]
        species += listed
        by_cat[cat] = sum(s['sightings'] for s in listed)
    return {'total_sightings': first['count'], 'by_category': by_cat,
            'threatened_species': species}


def classify(summary):
    cat = summary['by_category']
    if cat.get('CR', 0) or cat.get('EN', 0):
        return 'highly_critical'
    if cat.get('VU', 0):
        return 'critical'
    return 'watch' if summary['total_sightings'] else 'low'


def merge(sums):
    out = {'total_sightings': 0, 'by_category': {}}
    sp = {}
    for s in sums:
        out['total_sightings'] += s['total_sightings']
        for k, v in s['by_category'].items():
            out['by_category'][k] = out['by_category'].get(k, 0) + v
        for x in s['threatened_species']:
            key = (x['name'], x['category'])
            sp[key] = sp.get(key, 0) + x['sightings']
    out['threatened_species'] = [{'name': n, 'category': c, 'sightings': v}
                                 for (n, c), v in sorted(sp.items(), key=lambda kv: -kv[1])]
    return out


# Zwischenspeicher
def _init():
    with closing(db.conn()) as c, c:
        c.execute('''CREATE TABLE IF NOT EXISTS wildlife_cells (
            ix INTEGER, iy INTEGER, data TEXT, ts REAL, PRIMARY KEY (ix, iy))''')


def _cached(cells):
    _init()
    limit = time.time() - TTL_DAYS * 86400
    out = {}
    with closing(db.conn()) as c:
        for ix, iy in cells:
            row = c.execute('SELECT data FROM wildlife_cells WHERE ix=? AND iy=? AND ts>?',
                            (ix, iy, limit)).fetchone()
            if row:
                out[(ix, iy)] = json.loads(row['data'])
    return out


def _store(cell, summary):
    with closing(db.conn()) as c, c:
        c.execute('INSERT OR REPLACE INTO wildlife_cells VALUES (?,?,?,?)',
                  (cell[0], cell[1], json.dumps(summary), time.time()))


def _fetch_one(cell):
    try:
        return cell, summarize(*cell)
    except Exception as e:
        print('GBIF-Fehler bei Zelle', cell, '-', type(e).__name__)
        return cell, None


def fetch_cells(cells, max_fetch=None):
    # Liefert {Zelle: Zusammenfassung oder None, wenn noch unbekannt}
    max_fetch = max_fetch or MAX_FETCH
    cells = list(dict.fromkeys(cells))
    out = _cached(cells)
    missing = [c for c in cells if c not in out][:max_fetch]
    if missing:
        with ThreadPoolExecutor(WORKERS) as pool:
            for cell, summary in pool.map(_fetch_one, missing):
                if summary is not None:
                    _store(cell, summary)
                    out[cell] = summary
    return {c: out.get(c) for c in cells}
