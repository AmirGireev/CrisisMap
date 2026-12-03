# Tests für die Live-Quellen (FIRMS, USGS, GDACS), die Haltbarkeit der Ereignisse und /events (ohne Internet).
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import db
from app.ingest import common, firms, gdacs, run as run_mod, usgs
from app.main import app
from tests.conftest import Resp, make_event

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def patch_get(monkeypatch, module, resp):
    seen = []

    def fake(url, params=None, timeout=None):
        seen.append((url, params))
        return resp
    monkeypatch.setattr(module.httpx, 'get', fake)
    return seen


@pytest.fixture
def uhr(monkeypatch):
    # Künstliche Uhrzeit, die Tests weiterstellen können
    t = {'now': NOW}
    monkeypatch.setattr(db, 'now', lambda: t['now'])
    return t


def test_texte_werden_gesaeubert_und_gekuerzt():
    assert common.clean('a\x00b\nc') == 'a b c'
    assert len(common.clean('x' * 500)) == 120
    assert common.clean('x' * 500, 10) == 'x' * 10


def test_build_gibt_none_bei_ungueltigen_daten():
    ok = dict(id='a', type='fire', lat=39.0, lon=-8.0, severity=1, ts=NOW,
              valid_until=NOW + timedelta(hours=1), source='x')
    assert common.build(**ok) is not None
    assert common.build(**{**ok, 'lat': 999}) is None
    assert common.build(**{**ok, 'valid_until': NOW - timedelta(hours=1)}) is None


def quake(id, lon, lat, mag=3.0, ms=1780000000000):
    return {'id': id, 'geometry': {'coordinates': [lon, lat, 10]},
            'properties': {'mag': mag, 'time': ms, 'place': 'Test'}}


def test_usgs_parst_und_filtert(monkeypatch):
    data = {'features': [quake('a', -10.0, 37.0), quake('b', -27.0, 38.0), {'id': 'kaputt'},
                         quake('c', -9.0, 38.0, mag=None), quake('d', -3.7, 40.4)]}
    seen = patch_get(monkeypatch, usgs, Resp(data))
    out = usgs.fetch()
    assert [e.id for e in out] == ['usgs-a', 'usgs-c']
    a = out[0]
    assert a.type == 'earthquake' and a.severity == 3.0 and a.source == 'USGS'
    assert a.valid_until - a.ts == timedelta(days=7) and a.ts.tzinfo is not None
    assert out[1].severity == 0
    assert seen[0][1]['minlongitude'] == -13.0


def test_usgs_fehlerstatus(monkeypatch):
    patch_get(monkeypatch, usgs, Resp(status=500))
    with pytest.raises(httpx.HTTPStatusError):
        usgs.fetch()


CSV = ('latitude,longitude,acq_date,acq_time,frp,confidence\n'
       '38.7,-9.1,2026-12-01,1230,12.5,n\n'
       '40.2,-6.3,2026-12-01,1230,9.0,n\n'
       '38.7,-27.2,2026-12-01,1230,9.0,n\n'
       '39.0,-8.0,2026-12-01,1230,abc,n\n'
       '41.0,-8.0,2026-12-01,142,3.0,h\n'
       '41.5,-8.0,2026-13-45,1230,3.0,n\n')


def test_firms_nur_portugal_mit_haltbarkeit(monkeypatch):
    monkeypatch.setenv('FIRMS_MAP_KEY', 'geheim')
    patch_get(monkeypatch, firms, Resp(text=CSV))
    out = firms.fetch()
    assert len(out) == 2
    e = out[0]
    assert e.type == 'fire' and e.severity == 12.5 and e.source == 'NASA FIRMS'
    assert e.ts == datetime(2026, 12, 1, 12, 30, tzinfo=timezone.utc)
    assert e.valid_until - e.ts == timedelta(hours=48)
    assert out[1].ts == datetime(2026, 12, 1, 1, 42, tzinfo=timezone.utc)  # 142 wird 0142
    assert out[1].props == {'confidence': 'h'}


def test_firms_falscher_key(monkeypatch):
    monkeypatch.setenv('FIRMS_MAP_KEY', 'geheim')
    patch_get(monkeypatch, firms, Resp(text='Invalid MAP_KEY'))
    with pytest.raises(RuntimeError):
        firms.fetch()


def test_firms_fehler_ohne_key_in_meldung(monkeypatch):
    monkeypatch.setenv('FIRMS_MAP_KEY', 'geheim')

    def boom(url, timeout=None):
        raise httpx.ConnectError('Fehler bei ' + url)
    monkeypatch.setattr(firms.httpx, 'get', boom)
    with pytest.raises(RuntimeError) as err:
        firms.fetch()
    assert 'geheim' not in str(err.value) and err.value.__cause__ is None


def test_firms_ohne_key(monkeypatch):
    monkeypatch.delenv('FIRMS_MAP_KEY', raising=False)
    with pytest.raises(KeyError):
        firms.fetch()


def storm(eid=1, lon=-30.0, lat=35.0, current='true', wind=150, name='Test Storm', typ='TC',
          modified='2026-12-01T06:00:00'):
    return {'geometry': {'type': 'Point', 'coordinates': [lon, lat]},
            'properties': {'eventtype': typ, 'eventid': eid, 'name': name, 'iscurrent': current,
                           'alertlevel': 'Orange', 'datemodified': modified,
                           'severitydata': {'severity': wind}}}


def test_gdacs_nur_aktuelle_stuerme_im_gebiet(monkeypatch):
    data = {'features': [
        storm(1, lon=-11.0, lat=37.0),
        storm(2, lon=-11.0, lat=37.0, current='false'),
        storm(3, lon=-40.0, lat=30.0),
        storm(4, lon=-11.0, lat=37.0, typ='EQ'),
        {'properties': {'eventtype': 'TC'}},
        storm(5, lon=-12.0, lat=38.0, name='X\x00' + 'y' * 300)]}
    seen = patch_get(monkeypatch, gdacs, Resp(data))
    out = gdacs.fetch(now=NOW)
    assert [e.id for e in out] == ['gdacs-TC-1', 'gdacs-TC-5']
    e = out[0]
    assert e.type == 'storm' and e.source == 'GDACS' and e.severity == 7.5
    assert e.valid_until == NOW + timedelta(hours=3) and e.ts <= NOW
    assert len(out[1].props['name']) == 120 and '\x00' not in out[1].props['name']
    assert seen[0][1]['eventlist'] == 'TC'


def test_gdacs_ohne_meldungen_ist_leer(monkeypatch):
    patch_get(monkeypatch, gdacs, Resp({'features': []}))
    assert gdacs.fetch(now=NOW) == []


def test_gdacs_fehlerstatus(monkeypatch):
    patch_get(monkeypatch, gdacs, Resp(status=503))
    with pytest.raises(httpx.HTTPStatusError):
        gdacs.fetch(now=NOW)


def test_nur_gueltige_ereignisse_werden_gespeichert(tmp_db):
    with pytest.raises(ValidationError):
        tmp_db.upsert([make_event(type='volcano')])
    with pytest.raises(ValidationError):
        tmp_db.upsert([make_event(valid_until=NOW - timedelta(days=9), ts=NOW - timedelta(days=10))
                       | {'lat': 123}])
    assert tmp_db.list_events() == []


def test_zeiten_werden_als_utc_text_gespeichert(tmp_db, uhr):
    tmp_db.upsert([make_event(ts=NOW, valid_until=NOW + timedelta(hours=5))])
    row = tmp_db.list_events()[0]
    assert row['ts'] == '2026-12-01T12:00:00Z' and row['valid_until'] == '2026-12-01T17:00:00Z'


def test_ereignis_verschwindet_ohne_zutun(tmp_db, uhr):
    tmp_db.upsert([make_event('kurz', ts=NOW, valid_until=NOW + timedelta(hours=1)),
                   make_event('lang', ts=NOW, valid_until=NOW + timedelta(hours=48))])
    assert {e['id'] for e in tmp_db.list_events()} == {'kurz', 'lang'}
    uhr['now'] = NOW + timedelta(hours=2)
    assert {e['id'] for e in tmp_db.list_events()} == {'lang'}
    uhr['now'] = NOW + timedelta(hours=49)
    assert tmp_db.list_events() == []


def test_aufraeumen_entfernt_abgelaufene(tmp_db, uhr):
    tmp_db.upsert([make_event('kurz', ts=NOW, valid_until=NOW + timedelta(hours=1)),
                   make_event('lang', ts=NOW, valid_until=NOW + timedelta(hours=48))])
    uhr['now'] = NOW + timedelta(hours=2)
    assert tmp_db.purge_expired() == 0
    assert [e['id'] for e in tmp_db.list_events()] == ['lang']
    uhr['now'] = NOW + timedelta(hours=1 + 49)
    assert tmp_db.purge_expired() == 1
    with closing(db.conn()) as c:
        assert [r['id'] for r in c.execute('SELECT id FROM events')] == ['lang']


def test_beendete_bleiben_48_stunden_als_rueckblick(tmp_db, uhr):
    tmp_db.upsert([make_event('kurz', 'earthquake', ts=NOW, valid_until=NOW + timedelta(hours=1)),
                   make_event('lang', ts=NOW, valid_until=NOW + timedelta(hours=48)),
                   make_event('s1', 'storm', ts=NOW, valid_until=NOW + timedelta(hours=3), source='GDACS')])
    assert tmp_db.list_ended() == []
    uhr['now'] = NOW + timedelta(hours=2)
    ended = tmp_db.list_ended()
    assert [e['id'] for e in ended] == ['kurz'] and ended[0]['ended_at'] == '2026-12-01T13:00:00Z'
    assert tmp_db.sync_source('GDACS', []) == 1
    assert [e['id'] for e in tmp_db.list_ended()] == ['s1', 'kurz']
    assert {e['id'] for e in tmp_db.list_events()} == {'lang'}
    assert [e['id'] for e in tmp_db.list_ended('storm')] == ['s1']
    uhr['now'] = NOW + timedelta(hours=1 + 47)
    assert [e['id'] for e in tmp_db.list_ended()] == ['lang', 's1', 'kurz']
    uhr['now'] = NOW + timedelta(hours=50)
    assert [e['id'] for e in tmp_db.list_ended()] == ['lang']
    uhr['now'] = NOW + timedelta(hours=100)
    assert tmp_db.list_ended() == []


def test_wieder_gemeldeter_sturm_ist_wieder_aktiv(tmp_db, uhr):
    st = make_event('s1', 'storm', ts=NOW, valid_until=NOW + timedelta(hours=3), source='IPMA')
    tmp_db.upsert([st])
    tmp_db.sync_source('IPMA', [])
    assert tmp_db.list_events() == [] and len(tmp_db.list_ended()) == 1
    tmp_db.upsert([st])
    assert len(tmp_db.list_events()) == 1 and tmp_db.list_ended() == []


def test_alte_tabelle_bekommt_spalte_fuer_das_ende(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB', str(tmp_path / 'alt.db'))
    with closing(db.conn()) as c, c:
        c.execute('CREATE TABLE events (id TEXT PRIMARY KEY, type TEXT, lat REAL, lon REAL, severity REAL, '
                  'ts TEXT, valid_until TEXT, source TEXT, props TEXT)')
    db.init()
    assert 'ended_ts' in {r['name'] for r in db.conn().execute('PRAGMA table_info(events)')}


def test_quelle_sync_entfernt_nur_verschwundene_derselben_quelle(tmp_db, uhr):
    tmp_db.upsert([make_event('s1', 'storm', ts=NOW, valid_until=NOW + timedelta(hours=3), source='GDACS'),
                   make_event('s2', 'storm', ts=NOW, valid_until=NOW + timedelta(hours=3), source='GDACS'),
                   make_event('f1', 'fire', ts=NOW, valid_until=NOW + timedelta(hours=48), source='NASA FIRMS')])
    assert tmp_db.sync_source('GDACS', ['s1']) == 1
    assert {e['id'] for e in tmp_db.list_events()} == {'s1', 'f1'}
    assert tmp_db.sync_source('GDACS', []) == 1  # GDACS führt nichts mehr aktiv
    assert {e['id'] for e in tmp_db.list_events()} == {'f1'}


def test_alte_tabelle_wird_umgestellt(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB', str(tmp_path / 'alt.db'))
    with closing(sqlite3.connect(db.DB)) as c, c:
        c.execute('CREATE TABLE events (id TEXT PRIMARY KEY, type TEXT, lat REAL, lon REAL, '
                  'severity REAL, ts TEXT, props TEXT)')
        c.execute("INSERT INTO events VALUES ('alt','fire',39.8,-8.0,5,'x','{}')")
    db.init()
    assert db.list_events() == []
    db.upsert([make_event('neu', props={'a': 1})])
    row = db.list_events()[0]
    assert row['id'] == 'neu' and row['props'] == '{"a": 1}' and row['source'] == 'test'
    assert row['valid_until'].endswith('Z') and row['ts'].endswith('Z')
    assert TestClient(app).get('/events').json()['features'][0]['properties']['props'] == {'a': 1}
    db.init()  # zweimal ist unproblematisch


def test_kaputte_zeilen_werden_beim_start_entfernt(tmp_db):
    with closing(db.conn()) as c, c:
        c.execute("INSERT INTO events (id, type, lat, lon, severity, ts, valid_until, source, props) "
                  "VALUES ('kaputt','fire',39,-8,1,'x','test','{}','x')")
    db.init()
    assert db.list_events() == []


def test_sql_text_ist_nur_text(tmp_db):
    tmp_db.upsert([make_event(id="x'); DROP TABLE events;--")])
    assert len(tmp_db.list_events()) == 1


def test_run_ein_fehler_stoppt_nicht(tmp_db, monkeypatch, capsys):
    ev_q = common.build(id='q1', type='earthquake', lat=37.0, lon=-10.0, severity=3, ts=NOW,
                        valid_until=NOW + timedelta(days=7), source='USGS')
    monkeypatch.setattr(usgs, 'fetch', lambda: [ev_q])
    monkeypatch.setattr(firms, 'fetch', lambda: (_ for _ in ()).throw(RuntimeError('kaputt')))
    monkeypatch.setattr(gdacs, 'fetch', lambda: [])
    monkeypatch.setattr(run_mod.ipma, 'fetch', lambda: [])
    counts = run_mod.run()
    assert counts['usgs'] == 1 and counts['firms'] is None and counts['gdacs'] == 0
    assert 'Fehler bei firms' in capsys.readouterr().out
    assert [e['id'] for e in tmp_db.list_events()] == ['q1']


def test_run_raeumt_auf_und_synct_stuerme(tmp_db, uhr, monkeypatch):
    tmp_db.upsert([make_event('alt', ts=NOW - timedelta(days=5), valid_until=NOW - timedelta(days=3)),
                   make_event('weg', 'storm', ts=NOW, valid_until=NOW + timedelta(hours=3),
                              source='GDACS')])
    monkeypatch.setattr(usgs, 'fetch', lambda: [])
    monkeypatch.setattr(firms, 'fetch', lambda: [])
    monkeypatch.setattr(gdacs, 'fetch', lambda: [])
    monkeypatch.setattr(run_mod.ipma, 'fetch', lambda: [])
    counts = run_mod.run()
    assert counts['abgelaufen_entfernt'] == 1
    assert tmp_db.list_events() == []


def test_events_ended_endpunkt(tmp_db, uhr):
    tmp_db.upsert([make_event('q1', 'earthquake', 37.0, -10.0, 3, ts=NOW, valid_until=NOW + timedelta(hours=1),
                              source='USGS'),
                   make_event('f1', 'fire', 39.8, -8.0, 7, ts=NOW, valid_until=NOW + timedelta(hours=48))])
    c = TestClient(app)
    assert c.get('/events/ended').json()['features'] == []
    uhr['now'] = NOW + timedelta(hours=3)
    out = c.get('/events/ended').json()['features']
    assert [x['properties']['id'] for x in out] == ['q1']
    assert out[0]['properties']['ended_ts'] == '2026-12-01T13:00:00Z' and out[0]['properties']['type'] == 'earthquake'
    assert [x['properties']['id'] for x in c.get('/events').json()['features']] == ['f1']
    assert c.get('/events/ended', params={'type': 'fire'}).json()['features'] == []


def test_events_endpunkt(tmp_db, uhr):
    tmp_db.upsert([make_event('f1', 'fire', 39.8, -8.0, 7, ts=NOW, valid_until=NOW + timedelta(hours=48),
                              source='NASA FIRMS', props={'confidence': 'h'}),
                   make_event('q1', 'earthquake', 37.0, -10.0, 3, ts=NOW,
                              valid_until=NOW + timedelta(hours=1), source='USGS')])
    c = TestClient(app)
    alle = c.get('/events').json()
    assert alle['type'] == 'FeatureCollection' and len(alle['features']) == 2
    f = next(x for x in alle['features'] if x['properties']['id'] == 'f1')
    assert f['geometry'] == {'type': 'Point', 'coordinates': [-8.0, 39.8]}
    assert set(f['properties']) == {'id', 'type', 'severity', 'ts', 'valid_until', 'source', 'props', 'near'}
    assert f['properties']['valid_until'] == '2026-12-03T12:00:00Z'
    assert f['properties']['props'] == {'confidence': 'h'}
    nur = c.get('/events', params={'type': 'fire'}).json()
    assert [x['properties']['id'] for x in nur['features']] == ['f1']
    uhr['now'] = NOW + timedelta(hours=2)
    assert [x['properties']['id'] for x in c.get('/events').json()['features']] == ['f1']
    uhr['now'] = NOW + timedelta(hours=49)
    assert c.get('/events').json()['features'] == []


def test_events_leer_und_sql_im_filter(tmp_db):
    c = TestClient(app)
    assert c.get('/events').json()['features'] == []
    assert c.get('/events', params={'type': "x' OR '1'='1"}).json()['features'] == []
