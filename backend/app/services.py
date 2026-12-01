# Baut die Brand-Prognose, bewertet Tiere in den Zonen und macht daraus GeoJSON.
from shapely.geometry import mapping

from app.models.clusters import fire_clusters
from app.models.fire_spread import band
from app.models.weather import wind_forecast
from app.wildlife import gbif

MAX_CLUSTERS = 20
ORDER = ['low', 'watch', 'critical', 'highly_critical']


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
    zones = build_forecast(points, hours_list, speed_factor, turn_deg)
    # Mögliche Zone zählt, also auch das Unsicherheitsband. Frühe Zeiten zuerst laden.
    cells = [gbif.zone_cells(z['poly']) for z in zones]
    order = sorted(range(len(zones)), key=lambda i: zones[i]['hours'])
    data = gbif.fetch_cells([c for i in order for c in cells[i]])
    results = []
    for z, zc in zip(zones, cells):
        sums = [data[c] for c in zc if data.get(c)]
        incomplete = len(sums) < len(zc)
        level = 'unknown' if incomplete and not sums else gbif.classify(gbif.merge(sums))
        results.append({**z, 'wildlife': gbif.merge(sums), 'level': level,
                        'incomplete': incomplete})
    return results


def overall_level(results):
    known = [r['level'] for r in results if r['level'] in ORDER]
    if not known:
        return 'unknown' if results else 'low'
    return max(known, key=ORDER.index)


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
