# Baut die Brand-Prognose, bewertet die Gefahr für Schutzgebiete und macht daraus GeoJSON.
from shapely.geometry import mapping
from shapely.ops import unary_union

from app.models.clusters import fire_clusters
from app.models.fire_spread import band
from app.models.weather import wind_forecast
from app.wildlife import gbif, habitat

MAX_CLUSTERS = 20
ORDER = ['low', 'critical', 'highly_critical']


def build_forecast(points, hours_list=(0, 3, 6, 12), speed_factor=1.0, turn_deg=0.0):
    feats = []
    for cl in sorted(fire_clusters(points), key=lambda x: -x['frp'])[:MAX_CLUSTERS]:
        c = cl['centroid']
        try:
            raw = wind_forecast(c.y, c.x, 24)
        except Exception as e:
            # Ein Herd ohne Winddaten bekommt keine Prognose, die anderen schon
            print('Kein Wind für', cl['id'], '-', type(e).__name__)
            continue
        winds = [(s * speed_factor, (d + turn_deg) % 360) for s, d in raw]
        for h in hours_list:
            core, possible, wind_from = band(cl, winds, h)
            feats.append({'cluster': cl['id'], 'hours': h, 'poly': possible, 'core': core,
                          'origin': (c.x, c.y), 'spread_bearing': (wind_from + 180) % 360})
    return feats


def assess(points, hours_list=(0, 3, 6, 12), speed_factor=1.0, turn_deg=0.0):
    # Hohe Gefahr, wenn die mögliche Zone Schutzgebiete mit stark gefährdeten Säugetieren oder Reptilien erreicht
    zones = build_forecast(points, hours_list, speed_factor, turn_deg)
    if not habitat.available():
        return [{**z, 'level': 'unknown', 'incomplete': True, 'areas': [], 'species': []}
                for z in zones]
    st = habitat.state()
    areas, tree = habitat.areas_tree()
    targets = set(habitat.target_cells())
    results = []
    for z in zones:
        poly = z['poly']
        area_names = sorted({areas[i]['name'] for i in tree.query(poly, predicate='intersects')})
        hit = [q for q in st['qualifying'] if poly.intersects(q['geom'])]
        totals = {}
        for q in hit:
            for x in q['species']:
                key = (x['name'], x['category'])
                totals[key] = totals.get(key, 0) + x['sightings']
        species = [{'name': n, 'category': c, 'sightings': v}
                   for (n, c), v in sorted(totals.items(), key=lambda kv: -kv[1])]
        incomplete = any(c in targets and c not in st['known'] for c in gbif.zone_cells(poly))
        level = 'highly_critical' if hit else ('critical' if area_names else 'low')
        results.append({**z, 'level': level, 'incomplete': incomplete, 'areas': area_names,
                        'species': species})
    return results


def overall_level(results):
    known = [r['level'] for r in results if r['level'] in ORDER]
    if not known:
        return 'unknown' if results else 'low'
    return max(known, key=ORDER.index)


def zones_from(results):
    # Alle Herde zusammen: pro Zeitpunkt eine Fläche (mögliche Zone)
    hours = sorted({r['hours'] for r in results})
    return {h: unary_union([r['poly'] for r in results if r['hours'] == h]) for h in hours}


def to_geojson(items):
    feats = []
    for i in items:
        for key, name in (('poly', 'possible'), ('core', 'core')):
            if key in i:
                props = {'cluster': i['cluster'], 'hours': i['hours'], 'band': name,
                         'estimate': True}
                if 'level' in i:
                    props['level'] = i['level']
                feats.append({'type': 'Feature', 'geometry': mapping(i[key]),
                              'properties': props})
    return {'type': 'FeatureCollection', 'features': feats}
