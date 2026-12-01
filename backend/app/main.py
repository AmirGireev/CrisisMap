# Startpunkt der API mit /health, /events, /forecast, /wildlife, /habitat, /protected, /escape, /warnings und /refuge.
import functools
import json
from contextlib import asynccontextmanager, closing

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from app import db, services
from app.region import in_land
from app.routing import graph as routing, places as places_mod
from app.wildlife import habitat, refuge

load_dotenv()


@asynccontextmanager
async def lifespan(_):
    # Tier-Daten beim Start im Hintergrund nachladen, damit der Alarm automatisch funktioniert
    habitat.ensure_filling()
    yield


app = FastAPI(title='WildGuard API', lifespan=lifespan)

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


@app.get('/wildlife')
def wildlife():
    habitat.ensure_filling()
    res = services.assess(load_fire_points())
    return {'available': habitat.available(), 'level': services.overall_level(res),
            'incomplete': any(r['incomplete'] for r in res),
            'geojson': services.to_geojson(res),
            'zones': [{'cluster': r['cluster'], 'hours': r['hours'], 'level': r['level'],
                       'incomplete': r['incomplete'], 'areas': r['areas'][:4],
                       'species': r['species'][:5]} for r in res]}


@app.get('/protected')
def protected():
    # Schutzgebiete für die Karte, die Datei bleibt im Speicher
    if not refuge.has_file():
        return {'available': False, 'geojson': {'type': 'FeatureCollection', 'features': []}}
    return {'available': True, 'geojson': _protected_geojson()}


@functools.lru_cache(maxsize=1)
def _protected_geojson():
    with open(refuge.FILE, encoding='utf-8') as f:
        return json.load(f)


def _zones():
    return services.zones_from(services.build_forecast(load_fire_points()))


@app.get('/escape')
def escape(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)):
    if not in_land(lat, lon):
        return {'state': 'outside'}
    return routing.escape_route((lon, lat), _zones())


@app.get('/warnings')
def warnings():
    return places_mod.check_places(_zones())


@app.get('/refuge')
def refuge_areas():
    if not refuge.has_file():
        return {'available': False, 'refuges': [],
                'note': 'Natura-2000-Datei fehlt (siehe app.wildlife.prepare_natura)'}
    fc = services.build_forecast(load_fire_points())
    if not fc:
        return {'available': True, 'refuges': []}
    hmax = max(f['hours'] for f in fc)
    areas = refuge.load_areas()
    out = []
    for f in fc:
        if f['hours'] == hmax:
            r = refuge.nearest_refuge(f['origin'], f['spread_bearing'], f['poly'], areas)
            if r:
                out.append({'cluster': f['cluster'], **r})
    return {'available': True, 'refuges': out,
            'note': 'Schätzung: Luftlinie in Richtung weg vom Feuer, keine Route'}


@app.get('/habitat')
def habitat_map():
    return habitat.snapshot()
