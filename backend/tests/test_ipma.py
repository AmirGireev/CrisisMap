# Tests für die IPMA-Warnungen als Atlantik-Stürme (ohne Internet).
from datetime import datetime, timedelta, timezone

import pytest

from app import db
from app.ingest import ipma, run as run_mod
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


def test_nur_orange_und_rot_wind_und_wellen_im_gebiet():
    state['warn'] = [
        warning(), warning('Agitação Marítima', 'PTO', 'red'), warning(level='yellow'), warning(level='green'),
        warning('Trovoada'), warning(area='MCS'), warning(area='XXX'), {'kaputt': 1}]
    out = ipma.fetch(NOW)
    assert sorted(e.id for e in out) == ['ipma-sea-PTO', 'ipma-wind-LSB']
    wind = next(e for e in out if e.id == 'ipma-wind-LSB')
    assert wind.type == 'storm' and wind.source == 'IPMA' and wind.severity == 6.0
    assert (wind.lat, wind.lon) == (38.766, -9.1286) and wind.props['kind'] == 'Winter storm'
    assert wind.props['place'] == 'Lisboa' and 'name' not in wind.props
    assert wind.props['alert'] == 'Orange'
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


def test_starkregen_nur_bei_rot_als_ueberschwemmung():
    state['warn'] = [warning('Precipitação', 'LSB', 'red'), warning('Precipitação', 'PTO', 'orange'),
                     warning('Precipitação', 'LSB', 'yellow'), warning('Precipitação', 'MCS', 'red')]
    out = ipma.fetch(NOW)
    assert [e.id for e in out] == ['ipma-flood-LSB']
    e = out[0]
    assert e.type == 'flood' and e.source == 'IPMA' and e.severity == 9.0
    assert e.props == {'kind': 'Flood', 'place': 'Lisboa', 'alert': 'Red'}


def test_wind_und_regen_im_selben_bezirk_sind_zwei_meldungen():
    state['warn'] = [warning(), warning('Precipitação', level='red')]
    assert sorted((e.type, e.id) for e in ipma.fetch(NOW)) == [('flood', 'ipma-flood-LSB'), ('storm', 'ipma-wind-LSB')]
