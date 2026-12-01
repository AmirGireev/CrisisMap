# Startpunkt der API mit /health, /events, /forecast und /wildlife.
from contextlib import closing

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from app import db, services

load_dotenv()

app = FastAPI(title='WildGuard API')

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
    db.init()
    with closing(db.conn()) as c:
        q = 'SELECT * FROM events' + (' WHERE type=?' if type else '')
        rows = c.execute(q, (type,) if type else ()).fetchall()
    return {'type': 'FeatureCollection', 'features': [{
        'type': 'Feature',
        'geometry': {'type': 'Point', 'coordinates': [r['lon'], r['lat']]},
        'properties': {'id': r['id'], 'type': r['type'],
                       'severity': r['severity'], 'ts': r['ts']}} for r in rows]}


def load_fire_points():
    db.init()
    with closing(db.conn()) as c:
        rows = c.execute('SELECT * FROM events WHERE type=?', ('fire',)).fetchall()
    return [dict(r) for r in rows]


@app.get('/forecast')
def forecast():
    return services.to_geojson(services.build_forecast(load_fire_points()))


@app.get('/wildlife')
def wildlife():
    res = services.assess(load_fire_points())
    return {'level': services.overall_level(res),
            'incomplete': any(r['incomplete'] for r in res),
            'geojson': services.to_geojson(res),
            'zones': [{'cluster': r['cluster'], 'hours': r['hours'], 'level': r['level'],
                       'incomplete': r['incomplete'],
                       'species': r['wildlife']['threatened_species'][:5]} for r in res]}
