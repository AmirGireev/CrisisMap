# Markiert Orte mit starken Böen oder viel Regen in den nächsten Stunden (Open-Meteo).
import httpx

from app.region import BBOX_LAND, in_land

URL = 'https://api.open-meteo.com/v1/forecast'
STEP = 0.5
HOURS = 12
GUST_KMH = 80
RAIN_MM = 10
CHUNK = 40


def grid():
    w, s, e, n = BBOX_LAND
    pts = []
    lat = s
    while lat <= n + 1e-9:
        lon = w
        while lon <= e + 1e-9:
            if in_land(lat, lon):
                pts.append((round(lat, 2), round(lon, 2)))
            lon += STEP
        lat += STEP
    return pts


def fetch():
    pts = grid()
    out = []
    for i in range(0, len(pts), CHUNK):
        chunk = pts[i:i + CHUNK]
        r = httpx.get(URL, params={
            'latitude': ','.join(str(p[0]) for p in chunk),
            'longitude': ','.join(str(p[1]) for p in chunk),
            'hourly': 'wind_gusts_10m,precipitation',
            'wind_speed_unit': 'kmh', 'forecast_hours': HOURS}, timeout=30)
        r.raise_for_status()
        data = r.json()
        if isinstance(data, dict):
            data = [data]
        for (lat, lon), item in zip(chunk, data):
            ev = _event(lat, lon, item)
            if ev:
                out.append(ev)
    return out


def _event(lat, lon, item):
    try:
        h = item['hourly']
        gusts = [float(g or 0) for g in h['wind_gusts_10m']]
        rain = [float(x or 0) for x in h['precipitation']]
        times = h['time']
    except (KeyError, TypeError, ValueError):
        return None
    if not gusts or not rain:
        return None
    gust, mm = max(gusts), max(rain)
    if gust < GUST_KMH and mm < RAIN_MM:
        return None
    peak = gusts.index(gust) if gust >= GUST_KMH else rain.index(mm)
    return {'id': f'storm-{lat}-{lon}', 'type': 'storm', 'lat': lat, 'lon': lon,
            'severity': round(max(gust / 10, mm), 1), 'ts': str(times[peak]),
            'props': {'gust_kmh': gust, 'rain_mm_h': mm}}
