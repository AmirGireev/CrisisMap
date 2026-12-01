# Findet Schutzgebiete mit stark gefährdeten Säugetieren und Reptilien und lädt die Sichtungen selbst nach.
import functools
import threading
import time

from shapely.geometry import mapping
from shapely.ops import unary_union
from shapely.strtree import STRtree

from app.wildlife import gbif, refuge

CHUNK = 30
RETRY_WAIT = 30  # Sekunden Pause, wenn GBIF nicht antwortet
MAX_FAILS = 3
_lock = threading.Lock()
_worker = None


def available():
    return refuge.has_file()


@functools.lru_cache(maxsize=1)
def areas_tree():
    areas = refuge.load_areas()
    return areas, STRtree([a['geom'] for a in areas])


@functools.lru_cache(maxsize=1)
def target_cells():
    # Nur Quadrate, die ein Schutzgebiet berühren, brauchen Sichtungsdaten
    if not available():
        return []
    areas, _ = areas_tree()
    cells = {}
    for a in areas:
        for c in gbif.zone_cells(a['geom']):
            cells[c] = None
    return list(cells)


def state():
    cells = target_cells()
    known = gbif.cached_many(cells)
    qualifying = []
    if available():
        areas, tree = areas_tree()
        for cell, s in known.items():
            sp = gbif.qualifying(s)
            if not sp:
                continue
            box = gbif.cell_box(*cell)
            idx = tree.query(box, predicate='intersects')
            inside = unary_union([box.intersection(areas[i]['geom']) for i in idx])
            if not inside.is_empty:
                qualifying.append({'cell': cell, 'geom': inside, 'species': sp,
                                   'areas': sorted({areas[i]['name'] for i in idx})})
    return {'known': set(known), 'qualifying': qualifying, 'done': len(known),
            'total': len(cells)}


def _fill():
    global _worker
    fails = 0
    try:
        while fails < MAX_FAILS:
            cells = target_cells()
            known = gbif.cached_many(cells)
            missing = [c for c in cells if c not in known]
            if not missing:
                return
            got = gbif.fetch_cells(missing[:CHUNK], max_fetch=CHUNK)
            if any(got.values()):
                fails = 0
            else:
                fails += 1
                time.sleep(RETRY_WAIT)
    except Exception as e:
        print('Tier-Ebene: Nachladen abgebrochen -', type(e).__name__)
    finally:
        with _lock:
            _worker = None


def ensure_filling():
    # Startet das Nachladen im Hintergrund, falls noch Quadrate fehlen
    global _worker
    if not available():
        return False
    with _lock:
        if _worker is None:
            _worker = threading.Thread(target=_fill, daemon=True)
            _worker.start()
            return True
    return False


def snapshot():
    empty = {'type': 'FeatureCollection', 'features': []}
    if not available():
        return {'available': False, 'geojson': empty, 'species': [], 'done': 0, 'total': 0,
                'filling': False}
    st = state()
    filling = st['done'] < st['total']
    if filling:
        ensure_filling()
    feats, totals = [], {}
    for q in st['qualifying']:
        sp = sorted(q['species'], key=lambda x: -x['sightings'])
        for x in sp:
            key = (x['name'], x['category'])
            totals[key] = totals.get(key, 0) + x['sightings']
        feats.append({'type': 'Feature', 'geometry': mapping(q['geom']),
                      'properties': {'en': sum(x['sightings'] for x in sp),
                                     'names': [x['name'] for x in sp], 'species': sp[:6],
                                     'areas': q['areas'][:3]}})
    species = [{'name': n, 'category': c, 'sightings': v}
               for (n, c), v in sorted(totals.items(), key=lambda kv: -kv[1])]
    return {'available': True, 'geojson': {'type': 'FeatureCollection', 'features': feats},
            'species': species, 'done': st['done'], 'total': st['total'], 'filling': filling}
