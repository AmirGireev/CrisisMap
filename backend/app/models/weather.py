# Holt den Windverlauf der nächsten Stunden von Open-Meteo und merkt ihn sich kurz.
import time

import httpx

URL = 'https://api.open-meteo.com/v1/forecast'
TTL = 1800
_cache = {}


def wind_forecast(lat, lon, hours=24):
    # Pro Stunde (km/h, Grad), die Richtung ist die, AUS der der Wind kommt
    lat, lon = round(lat, 1), round(lon, 1)
    key = (lat, lon, hours)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    r = httpx.get(URL, params={
        'latitude': lat, 'longitude': lon,
        'hourly': 'wind_speed_10m,wind_direction_10m',
        'wind_speed_unit': 'kmh', 'forecast_hours': hours}, timeout=30)
    r.raise_for_status()
    h = r.json()['hourly']
    out = [(float(s or 0), float(d or 0) % 360)
           for s, d in zip(h['wind_speed_10m'], h['wind_direction_10m'])]
    if not out:
        raise ValueError('Keine Winddaten')
    _cache[key] = (time.time(), out)
    return out
