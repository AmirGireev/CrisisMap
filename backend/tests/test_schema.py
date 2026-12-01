# Tests für den Datenvertrag (Schema), das Gebiet und die Übereinstimmung mit den Frontend-Typen.
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import region
from app.main import app
from app.schema import Event, HazardModel, PlaceWarning, ProtectedAlert, Route, Zone

TS = '2026-12-01T10:00:00Z'
UNTIL = '2026-12-03T10:00:00Z'
GEO = {'type': 'Polygon', 'coordinates': []}


def event(**kw):
    e = {'id': 'firms-1', 'type': 'fire', 'lat': 39.8, 'lon': -8.0, 'severity': 8.5,
         'ts': TS, 'valid_until': UNTIL, 'source': 'NASA FIRMS', 'props': {'frp': 8.5}}
    e.update(kw)
    return e


# Event
def test_gueltiges_event_wird_angenommen():
    e = Event(**event())
    assert e.type == 'fire' and e.ts.tzinfo is not None
    assert e.model_dump(mode='json')['ts'].endswith('Z')


def test_zeit_mit_anderer_zone_wird_zu_utc():
    e = Event(**event(ts='2026-12-01T11:00:00+01:00', valid_until='2026-12-03T11:00:00+01:00'))
    assert e.ts.isoformat() == '2026-12-01T10:00:00+00:00'


@pytest.mark.parametrize('kaputt', [
    {'type': 'flood'},
    {'lat': 91},
    {'lon': -181},
    {'severity': -1},
    {'severity': float('nan')},
    {'severity': float('inf')},
    {'ts': '2026-12-01T10:00:00'},
    {'valid_until': '2026-12-01T09:00:00Z'},
    {'valid_until': TS},
    {'id': ''},
    {'id': 'x' * 201},
    {'source': ''},
    {'source': 'x' * 41},
    {'props': {'text': 'x' * 3000}},
    {'props': {'a': object()}},
    {'props': 'kein dict'},
    {'ts': 'gestern'},
    {'lat': 'abc'},
])
def test_kaputtes_event_wird_abgelehnt(kaputt):
    with pytest.raises(ValidationError):
        Event(**event(**kaputt))


def test_fehlendes_und_zusaetzliches_feld():
    e = event()
    del e['valid_until']
    with pytest.raises(ValidationError):
        Event(**e)
    with pytest.raises(ValidationError):
        Event(**event(extra='mehr'))


def test_alle_drei_typen():
    for t in ('fire', 'earthquake', 'storm'):
        assert Event(**event(type=t)).type == t


# Schätzungen tragen estimate: true
def test_schaetzungen_sind_immer_markiert():
    assert Zone(cluster='c', hours=3, band='core', geometry=GEO).estimate is True
    assert ProtectedAlert(cluster='c', area_code='PT1', area_name='Serra', hours=6).estimate is True
    assert Route(state='ok', minutes=5.0).estimate is True
    assert PlaceWarning(name='A', lat=39, lon=-8, status_now='ok').estimate is True
    for kaputt in (
        lambda: Zone(cluster='c', hours=3, band='core', geometry=GEO, estimate=False),
        lambda: ProtectedAlert(cluster='c', area_code='PT1', area_name='S', hours=6, estimate=False),
        lambda: Route(state='ok', estimate=False),
        lambda: PlaceWarning(name='A', lat=39, lon=-8, status_now='ok', estimate=False),
    ):
        with pytest.raises(ValidationError):
            kaputt()


def test_route_und_warnung_regeln():
    with pytest.raises(ValidationError):
        Route(state='fliegen')
    with pytest.raises(ValidationError):
        Route(state='ok', minutes=float('nan'))
    with pytest.raises(ValidationError):
        PlaceWarning(name='A', lat=39, lon=-8, status_now='kaputt')
    w = PlaceWarning(name='A', lat=39, lon=-8, status_now='tight', by_hour={0: 'ok', 3: 'tight'},
                     latest_departure_h=3)
    assert w.by_hour[3] == 'tight'


# HazardModel
def test_hazardmodel_leer_und_voll():
    assert HazardModel().model_dump() == {'events': [], 'zones': [], 'protected_alerts': [],
                                          'routes': [], 'warnings': []}
    voll = HazardModel(
        events=[event()],
        zones=[{'cluster': 'c', 'hours': 6, 'band': 'possible', 'geometry': GEO}],
        protected_alerts=[{'cluster': 'c', 'area_code': 'PT1', 'area_name': 'Serra', 'hours': 6}],
        routes=[{'state': 'dead_end'}],
        warnings=[{'name': 'A', 'lat': 39, 'lon': -8, 'status_now': 'dead_end'}])
    assert HazardModel.model_validate_json(voll.model_dump_json()) == voll


def test_hazardmodel_lehnt_kaputte_teile_ab():
    with pytest.raises(ValidationError):
        HazardModel(events=[event(type='flood')])
    with pytest.raises(ValidationError):
        HazardModel(unbekannt=[])


# Gebiet (region.py)
@pytest.mark.parametrize('name,lat,lon', [
    ('Lissabon', 38.72, -9.14), ('Porto', 41.15, -8.61), ('Faro', 37.02, -7.93)])
def test_orte_in_portugal(name, lat, lon):
    assert region.in_land(lat, lon), name


@pytest.mark.parametrize('name,lat,lon', [
    ('Madrid', 40.42, -3.70), ('Azoren', 38.7, -27.2), ('Madeira', 32.65, -16.9),
    ('Sevilla', 37.39, -5.99), ('Atlantik', 39.0, -11.0)])
def test_orte_nicht_an_land(name, lat, lon):
    assert not region.in_land(lat, lon), name


def test_atlantik_liegt_im_meeresgebiet_azoren_und_madeira_nicht():
    assert region.in_sea_box(36.0, -10.0)
    assert region.in_sea_box(39.0, -11.5)
    assert not region.in_sea_box(38.7, -27.2)
    assert not region.in_sea_box(32.65, -16.9)
    assert not region.in_sea_box(40.42, -3.70)


def test_health():
    r = TestClient(app).get('/health')
    assert r.status_code == 200 and r.json() == {'ok': True}


# Frontend-Typen passen zum Schema
TS_FILE = Path(__file__).resolve().parents[2] / 'frontend' / 'lib' / 'hazardModel.ts'


def ts_fields(name):
    text = TS_FILE.read_text(encoding='utf-8')
    body = re.search(r'export interface ' + name + r' \{(.*?)\n\}', text, re.S).group(1)
    return set(re.findall(r'^\s+(\w+)\??:', body, re.M))


@pytest.mark.parametrize('model,ts_name', [
    (Event, 'HazardEvent'), (Zone, 'Zone'), (ProtectedAlert, 'ProtectedAlert'),
    (Route, 'Route'), (PlaceWarning, 'PlaceWarning'), (HazardModel, 'HazardModel')])
def test_typen_im_frontend_stimmen(model, ts_name):
    assert ts_fields(ts_name) == set(model.model_fields), ts_name
