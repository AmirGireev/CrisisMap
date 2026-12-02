# Baut die Brand-Prognose und macht daraus Zonen und GeoJSON.
from shapely.geometry import mapping
from shapely.ops import unary_union

from app.models.clusters import fire_clusters
from app.models.fire_spread import band, mean_wind
from app.models.weather import wind_forecast

MAX_CLUSTERS = 20


def build_forecast(points, hours=(0, 3, 6, 12), speed_factor=1.0, turn_deg=0.0):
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
        for h in hours:
            core, possible, wind_from = band(cl, winds, h)
            feats.append({'cluster': cl['id'], 'hours': h, 'poly': possible, 'core': core,
                          'origin': (c.x, c.y), 'spread_bearing': (wind_from + 180) % 360,
                          'wind_kmh': mean_wind(winds, h)[0], 'wind_from': wind_from})
    return feats


def zones_from(results):
    # Alle Herde zusammen: pro Zeitpunkt eine Fläche (mögliche Zone)
    hours = sorted({r['hours'] for r in results})
    return {h: unary_union([r['poly'] for r in results if r['hours'] == h]) for h in hours}


def to_geojson(items):
    feats = []
    for i in items:
        for key, name in (('poly', 'possible'), ('core', 'core')):
            if key in i:
                props = {'cluster': i['cluster'], 'hours': i['hours'], 'band': name, 'estimate': True}
                if 'wind_kmh' in i:
                    props['wind_kmh'] = round(i['wind_kmh'], 1)
                    props['wind_from'] = round(i['wind_from'])
                feats.append({'type': 'Feature', 'geometry': mapping(i[key]),
                              'properties': props})
    return {'type': 'FeatureCollection', 'features': feats}
