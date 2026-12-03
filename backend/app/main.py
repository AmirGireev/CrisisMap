# Startpunkt der API mit /health, /events, /forecast, /protected, /protected-alerts, /escape, /warnings, /report, /simulate und /summary.
import asyncio
import json

from fastapi import FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from dotenv import load_dotenv

from app import db, services, simulation
from app.region import in_land
from app.models import weather
from app.routing import graph as routing, places, precompute
from app.protected import natura
from app.report import summary
from app.schema import SimulateRequest, SummaryRequest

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


def _event_feature(r, ended=False):
    props = {'id': r['id'], 'type': r['type'], 'severity': r['severity'], 'ts': r['ts'],
             'valid_until': r['valid_until'], 'source': r['source'], 'props': json.loads(r['props'] or '{}')}
    if ended:
        props['ended_ts'] = r['ended_at']
    if r['type'] == 'fire':
        props['near'] = places.nearest_place(r['lat'], r['lon'])
    return {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [r['lon'], r['lat']]},
            'properties': props}


@app.get('/events')
def events(type: str | None = None):
    # Nur gültige Ereignisse, mit Zeitstempel und "gültig bis", Brände mit dem nächsten Ort
    return {'type': 'FeatureCollection', 'features': [_event_feature(r) for r in db.list_events(type)]}


@app.get('/events/ended')
def events_ended(type: str | None = None):
    # Beendete Ereignisse der letzten 48 Stunden, nur als Rückblick, nicht mehr aktiv
    return {'type': 'FeatureCollection', 'features': [_event_feature(r, True) for r in db.list_ended(type)]}


@app.get('/status')
def status():
    # Wann die Datenquellen zuletzt abgerufen wurden
    last = db.load_result('ingest')
    return {'last_ingest': db.iso(last[0]) if last else None}


def _fire_forecast():
    return services.build_forecast(db.list_events('fire'))


@app.get('/forecast')
def forecast():
    return services.to_geojson(_fire_forecast())


@app.get('/wind')
def wind():
    # Wind über ganz Portugal, auch ohne Brände, bei Ausfall eine leere Liste
    try:
        return {'points': weather.wind_grid()}
    except Exception as e:
        print('Kein Wind-Raster -', type(e).__name__)
        return {'points': []}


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
            'alerts': natura.alerts(_fire_forecast())}


def _zones():
    # Vorberechnete Zonen, sonst frisch gerechnet
    return precompute.current_zones() or services.zones_from(_fire_forecast())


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


@app.get('/report')
def report():
    try:
        return simulation.current_report()
    except Exception as e:
        print('Lagebericht fehlgeschlagen -', type(e).__name__, e)
        return {'text': 'The situation report is currently unavailable.', 'source': 'fallback', 'estimate': True}


# Die Simulation ist schwer (Straßen laden): nur eine gleichzeitig, und wer schon weggeklickt hat, wird übersprungen
_sim_lock = asyncio.Lock()


@app.post('/simulate')
async def simulate(body: SimulateRequest, request: Request):
    speed, turn = simulation.snap(body)
    try:
        if body.quick:
            return await run_in_threadpool(simulation.quick, speed, turn)
        async with _sim_lock:
            if await request.is_disconnected():
                return {'state': 'cancelled'}
            return await run_in_threadpool(simulation.simulate, speed, turn)
    except Exception as e:
        print('Simulation fehlgeschlagen -', type(e).__name__, e)
        return {'state': 'unavailable'}


@app.post('/summary')
def ai_summary(body: SummaryRequest, request: Request):
    forwarded = request.headers.get('x-forwarded-for', '').split(',')[0].strip()
    if not summary.allow(forwarded or (request.client.host if request.client else 'unknown')):
        return JSONResponse({'detail': 'Too many requests, please wait a moment.'}, status_code=429)
    try:
        return summary.summarize(body)
    except Exception as e:
        print('Zusammenfassung fehlgeschlagen -', type(e).__name__, e)
        return {'text': summary.UNAVAILABLE, 'source': 'fallback', 'estimate': True}
