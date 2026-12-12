# Startpunkt der API mit /health, /ingest, /events, /events/ended, /status, /forecast, /wind, /forecast/test, /escape/test, /warnings/test, /protected, /protected-alerts, /validation, /escape, /warnings, /simulate und /summary.
import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from dotenv import load_dotenv

from app import db, services, simulation, testfires
from app.region import in_land
from app.ingest import trigger
from app.models import weather
from app.routing import graph as routing, places, precompute
from app.protected import natura
from app.report import summary
from app.validation import metrics as validation
from app.schema import EscapeTestRequest, SimulateRequest, SummaryRequest, TestFiresRequest

load_dotenv()

STALE_INGEST_MIN = 15


# Erlaubte Webseiten
def allowed_origins():
    raw = os.environ.get('ALLOWED_ORIGINS') or 'http://localhost:3000'
    return [o.strip().rstrip('/') for o in raw.split(',') if o.strip()]


@asynccontextmanager
async def lifespan(app):
    # Abruf beim Start
    if os.environ.get('AUTO_INGEST_ON_START') == '1':
        db.init()
        last = db.load_result('ingest')
        if not last or (db.now() - last[0]).total_seconds() > STALE_INGEST_MIN * 60:
            trigger.start()
    yield


app = FastAPI(title='CrisisMap API', lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_methods=['*'],
    allow_headers=['*'],
)


# Auch HEAD (Uptime-Dienst)
@app.api_route('/health', methods=['GET', 'HEAD'])
def health():
    return {'ok': True}


@app.post('/ingest', status_code=202)
def ingest(request: Request):
    # Token prüfen
    token = os.environ.get('INGEST_TOKEN') or ''
    if not token:
        return JSONResponse({'detail': 'Ingest is not enabled.'}, status_code=503)
    given = request.headers.get('x-ingest-token', '')
    if not secrets.compare_digest(given.encode(), token.encode()):
        return JSONResponse({'detail': 'Not allowed.'}, status_code=401)
    return {'started': trigger.start()}


# Als GeoJSON
def _event_feature(r, ended=False):
    props = {'id': r['id'], 'type': r['type'], 'severity': r['severity'], 'ts': r['ts'],
             'valid_until': r['valid_until'], 'source': r['source'], 'props': json.loads(r['props'] or '{}'),
             'minor': bool(r['minor'])}
    if ended:
        props['ended_ts'] = r['ended_at']
    if r['type'] == 'fire':
        props['near'] = places.nearest_place(r['lat'], r['lon'])
    return {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [r['lon'], r['lat']]},
            'properties': props}


@app.get('/events')
def events(type: str | None = None, minor: bool = False):
    return {'type': 'FeatureCollection', 'features': [_event_feature(r) for r in db.list_events(type, minor)]}


@app.get('/events/ended')
def events_ended(type: str | None = None, minor: bool = False):
    return {'type': 'FeatureCollection', 'features': [_event_feature(r, True) for r in db.list_ended(type, minor)]}


@app.get('/status')
def status():
    last = db.load_result('ingest')
    return {'last_ingest': db.iso(last[0]) if last else None}


def _fire_forecast():
    return services.build_forecast(db.list_events('fire'))


@app.get('/forecast')
def forecast():
    return services.to_geojson(_fire_forecast())


@app.get('/wind')
def wind():
    try:
        return {'points': weather.wind_grid()}
    except Exception as e:
        print('Kein Wind-Raster -', type(e).__name__)
        return {'points': []}


# Prüfung alter Brände
@app.get('/validation')
def validation_cases():
    summary = validation.load_summary()
    if not validation.has_file():
        return {'available': False, 'cases': [], 'summary': summary}
    return {'available': True, 'cases': validation.load(), 'summary': summary}


@app.get('/protected')
def protected():
    if not natura.has_file():
        return {'available': False, 'geojson': {'type': 'FeatureCollection', 'features': []}}
    return {'available': True, 'geojson': natura.geojson()}


@app.get('/protected-alerts')
def protected_alerts():
    return {'available': natura.has_file(),
            'alerts': natura.alerts(_fire_forecast())}


@app.post('/forecast/test')
def forecast_test(body: TestFiresRequest):
    # Test-Brände
    extra = testfires.extra_points(body.points)
    if not extra:
        return JSONResponse({'detail': 'Test fires must be on land.'}, status_code=422)
    forecast = services.build_forecast(testfires.all_points(extra))
    return {'zones': services.to_geojson(forecast), 'alerts': natura.alerts(forecast)}


def _zones():
    return precompute.current_zones() or services.zones_from(_fire_forecast())


@app.get('/escape')
def escape(lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)):
    # Nur Portugal
    if not in_land(lat, lon):
        return {'state': 'outside'}
    try:
        return routing.escape_route((lon, lat), _zones())
    except Exception as e:
        print('Route fehlgeschlagen -', type(e).__name__, e)
        return {'state': 'unavailable'}


@app.post('/escape/test')
def escape_test(body: EscapeTestRequest):
    extra = testfires.extra_points(body.points)
    if not extra:
        return JSONResponse({'detail': 'Test fires must be on land.'}, status_code=422)
    if not in_land(body.lat, body.lon):
        return {'state': 'outside'}
    try:
        return routing.escape_route((body.lon, body.lat), testfires.zones(extra))
    except Exception as e:
        print('Test-Route fehlgeschlagen -', type(e).__name__, e)
        return {'state': 'unavailable'}


@app.post('/warnings/test')
def warnings_test(body: TestFiresRequest):
    extra = testfires.extra_points(body.points)
    if not extra:
        return JSONResponse({'detail': 'Test fires must be on land.'}, status_code=422)
    try:
        return testfires.warnings(extra)
    except Exception as e:
        print('Test-Warnungen fehlgeschlagen -', type(e).__name__, e)
        return {'state': 'unavailable', 'places': []}


@app.get('/warnings')
def warnings():
    return precompute.warnings()


# Simulations-Sperre
_sim_lock = asyncio.Lock()


@app.post('/simulate')
async def simulate(body: SimulateRequest, request: Request):
    # Regler runden
    speed, turn = simulation.snap(body)
    extra = testfires.extra_points(body.points)
    try:
        if body.quick:
            return await run_in_threadpool(simulation.quick, speed, turn, extra)
        async with _sim_lock:
            if await request.is_disconnected():
                return {'state': 'cancelled'}
            return await run_in_threadpool(simulation.simulate, speed, turn, extra)
    except Exception as e:
        print('Simulation fehlgeschlagen -', type(e).__name__, e)
        return {'state': 'unavailable'}


@app.post('/summary')
def ai_summary(body: SummaryRequest, request: Request):
    # Anfrage-Limit
    forwarded = request.headers.get('x-forwarded-for', '').split(',')[0].strip()
    if not summary.allow(forwarded or (request.client.host if request.client else 'unknown')):
        return JSONResponse({'detail': 'Too many requests, please wait a moment.'}, status_code=429)
    try:
        return summary.summarize(body)
    except Exception as e:
        print('Zusammenfassung fehlgeschlagen -', type(e).__name__, e)
        return {'text': summary.UNAVAILABLE, 'source': 'fallback', 'estimate': True}
