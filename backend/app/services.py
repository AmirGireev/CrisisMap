# Baut die Brand-Prognose und macht daraus GeoJSON, auch für spätere Schritte nutzbar.
from shapely.geometry import mapping

from app.models.clusters import fire_clusters
from app.models.fire_spread import band
from app.models.weather import wind_forecast

MAX_CLUSTERS = 20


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


def to_geojson(items):
    feats = []
    for i in items:
        for key, name in (('poly', 'possible'), ('core', 'core')):
            if key in i:
                feats.append({'type': 'Feature', 'geometry': mapping(i[key]),
                              'properties': {'cluster': i['cluster'], 'hours': i['hours'],
                                             'band': name, 'estimate': True}})
    return {'type': 'FeatureCollection', 'features': feats}
