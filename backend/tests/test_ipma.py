# Tests für die IPMA-Warnungen (Stürme, Starkregen, Temperatur, Gelb als kleines Ereignis) und die IPMA-Erdbeben (ohne Internet).
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ingest import ipma, quakes, run as run_mod
from tests.conftest import Resp, make_event

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
AREAS = {'data': [
    {'idAreaAviso': 'LSB', 'local': 'Lisboa', 'latitude': '38.7660', 'longitude': '-9.1286'},
    {'idAreaAviso': 'LSB', 'local': 'Cascais', 'latitude': '38.7', 'longitude': '-9.4'},
    {'idAreaAviso': 'PTO', 'local': 'Porto', 'latitude': '41.1580', 'longitude': '-8.6294'},
    {'idAreaAviso': 'MCS', 'local': 'Funchal', 'latitude': '32.6485', 'longitude': '-16.9084'},
    {'idAreaAviso': 'KAPUTT', 'local': 'X', 'latitude': 'abc', 'longitude': '1'}]}


def warning(kind='Vento', area='LSB', level='orange', start='2026-12-01T10:00:00', end='2026-12-01T20:00:00'):
    return {'awarenessTypeName': kind, 'idAreaAviso': area, 'awarenessLevelID': level, 'startTime': start,
            'endTime': end, 'text': ''}


@pytest.fixture(autouse=True)
def netz(monkeypatch):
    ipma._areas = None
    monkeypatch.setattr(ipma.httpx, 'get', lambda url, params=None, timeout=None: Resp(AREAS) if 'distrits' in url else Resp(state['warn']))
    state['warn'] = []
    yield
    ipma._areas = None


state = {'warn': []}


def test_wind_und_wellen_im_gebiet_ohne_gruen():
    state['warn'] = [
        warning(), warning('Agitação Marítima', 'PTO', 'red'), warning(level='green'),
        warning('Trovoada'), warning(area='MCS'), warning(area='XXX'), {'kaputt': 1}]
    out = ipma.fetch(NOW)
    assert sorted(e.id for e in out) == ['ipma-sea-PTO', 'ipma-wind-LSB']
    wind = next(e for e in out if e.id == 'ipma-wind-LSB')
    assert wind.type == 'storm' and wind.source == 'IPMA' and wind.severity == 6.0
    assert (wind.lat, wind.lon) == (38.766, -9.1286) and wind.props['kind'] == 'Winter storm'
    assert wind.props['place'] == 'Lisboa' and 'name' not in wind.props
    assert wind.props['alert'] == 'Orange' and wind.minor is False
    sea = next(e for e in out if e.id == 'ipma-sea-PTO')
    assert sea.severity == 9.0 and sea.props['place'] == 'Porto' and sea.props['alert'] == 'Red'


def test_zeitfenster_wird_beachtet():
    state['warn'] = [warning(start='2026-12-01T15:00:00', end='2026-12-01T20:00:00'),
                     warning(area='PTO', start='2026-11-30T08:00:00', end='2026-12-01T11:00:00'),
                     warning('Agitação Marítima', start='2026-12-01T08:00:00', end='2026-12-01T13:00:00')]
    out = ipma.fetch(NOW)
    assert [e.id for e in out] == ['ipma-sea-LSB']
    assert out[0].valid_until == NOW + timedelta(hours=1)


def test_ohne_warnungen_leer_und_fehler_werden_gemeldet(monkeypatch):
    assert ipma.fetch(NOW) == []
    monkeypatch.setattr(ipma.httpx, 'get', lambda *a, **k: Resp(status=503))
    with pytest.raises(Exception):
        ipma.fetch(NOW)


def test_beendete_warnung_bleibt_als_rueckblick(tmp_db, monkeypatch):
    tmp_db.upsert([make_event('ipma-wind-LSB', 'storm', 38.7, -9.1, 6.0, source='IPMA',
                              props={'kind': 'Winter storm', 'place': 'Lisboa', 'alert': 'Orange'}),
                   make_event('gdacs-TC-1', 'storm', 36.0, -12.0, 3.0, source='GDACS', props={'name': 'ALPHA'})])
    run_mod.remember_ended_storms({'gdacs-TC-1'}, 'GDACS')
    assert tmp_db.load_result('storm_history')[1] == []
    run_mod.remember_ended_storms(set(), 'IPMA')
    kept = tmp_db.load_result('storm_history')[1]
    assert [h['id'] for h in kept] == ['ipma-wind-LSB'] and kept[0]['kind'] == 'Winter storm' and kept[0]['place'] == 'Lisboa'


def test_starkregen_rot_ist_flood_orange_ist_heavy_rain():
    state['warn'] = [warning('Precipitação', 'LSB', 'red'), warning('Precipitação', 'PTO', 'orange'),
                     warning('Precipitação', 'MCS', 'red')]
    out = {e.id: e for e in ipma.fetch(NOW)}
    assert sorted(out) == ['ipma-flood-LSB', 'ipma-flood-PTO']
    red, orange = out['ipma-flood-LSB'], out['ipma-flood-PTO']
    assert red.type == 'flood' and red.source == 'IPMA' and red.severity == 9.0
    assert red.props == {'kind': 'Flood', 'place': 'Lisboa', 'alert': 'Red'}
    assert orange.severity == 6.0 and orange.props == {'kind': 'Heavy rain', 'place': 'Porto', 'alert': 'Orange'}
    assert not red.minor and not orange.minor


def test_gelb_ist_ein_kleines_ereignis():
    state['warn'] = [warning('Precipitação', 'LSB', 'yellow'), warning(level='yellow', area='PTO'),
                     warning('Agitação Marítima', 'PTO', 'yellow')]
    out = {e.id: e for e in ipma.fetch(NOW)}
    assert sorted(out) == ['ipma-flood-LSB', 'ipma-sea-PTO', 'ipma-wind-PTO']
    assert all(e.minor and e.severity == 3.0 and e.props['alert'] == 'Yellow' for e in out.values())


def test_hoehere_stufe_gewinnt_im_selben_bezirk_und_art():
    state['warn'] = [warning(level='yellow'), warning(level='orange', start='2026-12-01T11:00:00')]
    out = ipma.fetch(NOW)
    assert [(e.id, e.severity, e.minor) for e in out] == [('ipma-wind-LSB', 6.0, False)]
    state['warn'].reverse()
    assert [(e.severity, e.minor) for e in ipma.fetch(NOW)] == [(6.0, False)]


def test_hitze_und_kaelte_sind_temperatur_warnungen():
    state['warn'] = [warning('Tempo Quente', 'LSB', 'red'), warning('Tempo Frio', 'PTO', 'yellow'),
                     warning('Tempo Frio', 'LSB', 'green'), warning('Tempo Quente', 'MCS', 'orange')]
    out = {e.id: e for e in ipma.fetch(NOW)}
    assert sorted(out) == ['ipma-cold-PTO', 'ipma-heat-LSB']
    heat, cold = out['ipma-heat-LSB'], out['ipma-cold-PTO']
    assert heat.type == cold.type == 'temperature'
    assert heat.props == {'kind': 'Heat warning', 'place': 'Lisboa', 'alert': 'Red'} and not heat.minor
    assert cold.props == {'kind': 'Cold warning', 'place': 'Porto', 'alert': 'Yellow'} and cold.minor


def test_wind_und_regen_im_selben_bezirk_sind_zwei_meldungen():
    state['warn'] = [warning(), warning('Precipitação', level='red')]
    assert sorted((e.type, e.id) for e in ipma.fetch(NOW)) == [('flood', 'ipma-flood-LSB'), ('storm', 'ipma-wind-LSB')]


QUAKES = {'data': [
    {'time': '2026-12-01T10:00:00', 'lat': '36.6', 'lon': '-7.7', 'magnitud': '3.2', 'obsRegion': 'Golfo de Cádiz', 'depth': 10},
    {'time': '2026-12-01T09:00:00', 'lat': '38.9', 'lon': '-9.2', 'magnitud': '2.0', 'obsRegion': 'E Mafra', 'depth': None},
    {'time': '2026-12-01T08:00:00', 'lat': '38.9', 'lon': '-9.2', 'magnitud': '1.9', 'obsRegion': 'klein'},
    {'time': '2026-12-01T08:10:00', 'lat': '38.9', 'lon': '-9.2', 'magnitud': '2.5', 'obsRegion': 'Grenze'},
    {'time': '2026-12-01T08:30:00', 'lat': '38.9', 'lon': '-9.2', 'magnitud': '1.4', 'obsRegion': 'zu schwach'},
    {'time': '2026-12-01T07:00:00', 'lat': '38.9', 'lon': '-9.2', 'magnitud': '-99.0', 'obsRegion': 'ohne Stärke'},
    {'time': '2026-12-01T06:00:00', 'lat': '38.4', 'lon': '-29.7', 'magnitud': '3.0', 'obsRegion': 'Azoren'},
    {'time': '2026-11-20T06:00:00', 'lat': '38.9', 'lon': '-9.2', 'magnitud': '3.0', 'obsRegion': 'zu alt'},
    {'time': '2026-12-02T20:00:00', 'lat': '38.9', 'lon': '-9.2', 'magnitud': '3.0', 'obsRegion': 'Zukunft'},
    {'time': 'kaputt', 'lat': '38.9', 'lon': '-9.2', 'magnitud': '3.0'}, {'kaputt': 1}]}


def test_erdbeben_ab_staerke_1_5_im_gebiet_unter_2_5_ist_klein(monkeypatch):
    monkeypatch.setattr(quakes.httpx, 'get', lambda url, params=None, timeout=None: Resp(QUAKES))
    out = quakes.fetch(NOW)
    assert sorted(e.severity for e in out) == [1.9, 2.0, 2.5, 3.2]
    assert {e.severity: e.minor for e in out} == {1.9: True, 2.0: True, 2.5: False, 3.2: False}
    q = next(e for e in out if e.severity == 3.2)
    assert q.type == 'earthquake' and q.source == quakes.SEISMIC and q.id.startswith('ipma-quake-2026-12-01T10:00:00')
    assert q.props == {'place': 'Golfo de Cádiz', 'depth_km': 10.0}
    assert q.valid_until - q.ts == timedelta(hours=24)
    mafra = next(e for e in out if e.severity == 2.0)
    assert mafra.props == {'place': 'E Mafra'}


def test_erdbeben_zeit_ist_portugiesische_ortszeit(monkeypatch):
    sommer = {'data': [{'time': '2026-07-01T12:00:00', 'lat': '38.9', 'lon': '-9.2', 'magnitud': '2.5'}]}
    monkeypatch.setattr(quakes.httpx, 'get', lambda *a, **k: Resp(sommer))
    out = quakes.fetch(datetime(2026, 7, 2, tzinfo=timezone.utc))
    assert out[0].ts == datetime(2026, 7, 1, 11, 0, tzinfo=timezone.utc)


def test_erdbeben_fehler_und_leere_liste(monkeypatch):
    monkeypatch.setattr(quakes.httpx, 'get', lambda *a, **k: Resp({'data': []}))
    assert quakes.fetch(NOW) == []
    monkeypatch.setattr(quakes.httpx, 'get', lambda *a, **k: Resp(status=503))
    with pytest.raises(Exception):
        quakes.fetch(NOW)


def test_warnungs_abgleich_beendet_keine_erdbeben(tmp_db):
    tmp_db.upsert([make_event('ipma-quake-x', 'earthquake', 36.6, -7.7, 3.2, source=quakes.SEISMIC),
                   make_event('ipma-wind-LSB', 'storm', 38.7, -9.1, 6.0, source='IPMA')])
    tmp_db.sync_source('IPMA', [])
    assert [e['id'] for e in tmp_db.list_events()] == ['ipma-quake-x']


def test_kleine_ereignisse_nur_auf_wunsch(tmp_db):
    tmp_db.upsert([make_event('gelb', 'storm', 38.7, -9.1, 3.0, source='IPMA', minor=True),
                   make_event('orange', 'storm', 38.7, -9.1, 6.0, source='IPMA')])
    assert [e['id'] for e in tmp_db.list_events()] == ['orange']
    assert {e['id'] for e in tmp_db.list_events(minor=True)} == {'gelb', 'orange'}
    tmp_db.sync_source('IPMA', [])
    assert tmp_db.list_ended() and [e['id'] for e in tmp_db.list_ended()] == ['orange']
    assert {e['id'] for e in tmp_db.list_ended(minor=True)} == {'gelb', 'orange'}


def test_events_endpoint_filtert_kleine_ereignisse(tmp_db):
    from app.main import app
    tmp_db.upsert([make_event('gelb', 'temperature', 38.7, -9.1, 3.0, source='IPMA', minor=True),
                   make_event('rot', 'temperature', 38.7, -9.1, 9.0, source='IPMA')])
    c = TestClient(app)
    assert [f['properties']['id'] for f in c.get('/events').json()['features']] == ['rot']
    both = {f['properties']['id']: f['properties'] for f in c.get('/events', params={'minor': 'true'}).json()['features']}
    assert set(both) == {'gelb', 'rot'} and both['gelb']['minor'] is True and both['rot']['minor'] is False
    assert c.get('/events/ended', params={'minor': 'true'}).json()['features'] == []
