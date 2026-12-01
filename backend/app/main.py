# Startpunkt der API mit /health und /events.
from contextlib import closing

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

from app import db, region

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


@app.get('/region')
def region_mask():
    return region.mask_geojson()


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
