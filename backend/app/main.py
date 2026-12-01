# Startpunkt der API mit /health, /events, /forecast, /protected, /protected-alerts, /escape und /warnings.
import json

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from app import db, services
from app.region import in_land
from app.routing import graph as routing, precompute
from app.protected import natura

load_dotenv()


app = FastAPI(title='CrisisMap API')

app.add_middleware(
    CORSMiddleware,
    allow_origins=['http://localhost:3000'],
    allow_methods=['*'],
    allow_headers=['*'],
)


@app.get('/health')
def health():
    return {'ok': True}


@app.get('/events')
def events(type: str | None = None):
    # Nur gültige Ereignisse, mit Zeitstempel und "gültig bis"
    return {'type': 'FeatureCollection', 'features': [{
        'type': 'Feature',
        'geometry': {'type': 'Point', 'coordinates': [r['lon'], r['lat']]},
        'properties': {'id': r['id'], 'type': r['type'], 'severity': r['severity'],
                       'ts': r['ts'], 'valid_until': r['valid_until'], 'source': r['source'],
                       'props': json.loads(r['props'] or '{}')}} for r in db.list_events(type)]}


def load_fire_points():
    return db.list_events('fire')


@app.get('/forecast')
def forecast():
    return services.to_geojson(services.build_forecast(load_fire_points()))


@app.get('/protected')
def protected():
    # Schutzgebiete für die Karte, die Datei bleibt im Speicher
    if not natura.has_file():
        return {'available': False, 'geojson': {'type': 'FeatureCollection', 'features': []}}
    return {'available': True, 'geojson': natura.geojson()}


@app.get('/protected-alerts')
def protected_alerts():
    # Reine Regel, keine KI: berührt die mögliche Zone ein Schutzgebiet?
    return {'available': natura.has_file(),
            'alerts': natura.alerts(services.build_forecast(load_fire_points()))}


def _zones():
    # Vorberechnete Zonen, sonst frisch gerechnet
    return precompute.current_zones() or services.zones_from(services.build_forecast(load_fire_points()))


@app.get('/escape')
def escape(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)):
    if not in_land(lat, lon):
        return {'state': 'outside'}
    try:
        return routing.escape_route((lon, lat), _zones())
    except Exception as e:
        print('Route fehlgeschlagen -', type(e).__name__, e)
        return {'state': 'unavailable'}


@app.get('/warnings')
def warnings():
    return precompute.warnings()
