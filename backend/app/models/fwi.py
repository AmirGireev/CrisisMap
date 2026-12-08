# Rechnet den kanadischen Fire Weather Index (Trockenheit von Brennstoff) aus Tageswerten und macht daraus einen Trockenheits-Faktor.
import math

# Startwerte nach dem Winter
START = {'ffmc': 85.0, 'dmc': 6.0, 'dc': 15.0}
# Tageslängen pro Monat
DMC_DAY = [6.5, 7.5, 9.0, 12.8, 13.9, 13.9, 12.4, 10.9, 9.2, 8.0, 7.0, 6.0]
DC_DAY = [-1.6, -1.6, -1.6, 0.9, 3.8, 5.8, 6.4, 5.0, 2.4, 0.4, -1.6, -1.6]
# Normalwerte für den Faktor
FFMC_REF = 90.0
BUI_REF = 80.0
FACTOR_MIN, FACTOR_MAX = 0.3, 3.0


def _moisture(ffmc):
    return 147.2 * (101 - ffmc) / (59.5 + ffmc)


# Feine Brennstoffe (Streu)
def ffmc(prev, temp, rh, wind, rain):
    mo = _moisture(prev)
    if rain > 0.5:
        rf = rain - 0.5
        mr = mo + 42.5 * rf * math.exp(-100 / (251 - mo)) * (1 - math.exp(-6.93 / rf))
        if mo > 150:
            mr += 0.0015 * (mo - 150) ** 2 * math.sqrt(rf)
        mo = min(mr, 250)
    ed = 0.942 * rh ** 0.679 + 11 * math.exp((rh - 100) / 10) + 0.18 * (21.1 - temp) * (1 - math.exp(-0.115 * rh))
    if mo > ed:
        ko = 0.424 * (1 - (rh / 100) ** 1.7) + 0.0694 * math.sqrt(wind) * (1 - (rh / 100) ** 8)
        m = ed + (mo - ed) * 10 ** (-ko * 0.581 * math.exp(0.0365 * temp))
    else:
        ew = 0.618 * rh ** 0.753 + 10 * math.exp((rh - 100) / 10) + 0.18 * (21.1 - temp) * (1 - math.exp(-0.115 * rh))
        if mo < ew:
            k1 = 0.424 * (1 - ((100 - rh) / 100) ** 1.7) + 0.0694 * math.sqrt(wind) * (1 - ((100 - rh) / 100) ** 8)
            m = ew - (ew - mo) * 10 ** (-k1 * 0.581 * math.exp(0.0365 * temp))
        else:
            m = mo
    return min(max(59.5 * (250 - m) / (147.2 + m), 0.0), 101.0)


# Mittlere Humusschicht
def dmc(prev, temp, rh, rain, month):
    temp = max(temp, -1.1)
    rk = 1.894 * (temp + 1.1) * (100 - rh) * DMC_DAY[month - 1] * 1e-4
    pr = prev
    if rain > 1.5:
        rw = 0.92 * rain - 1.27
        wmi = 20 + 280 / math.exp(0.023 * prev)
        if prev <= 33:
            b = 100 / (0.5 + 0.3 * prev)
        elif prev <= 65:
            b = 14 - 1.3 * math.log(prev)
        else:
            b = 6.2 * math.log(prev) - 17.2
        wmr = wmi + 1000 * rw / (48.77 + b * rw)
        pr = max(43.43 * (5.6348 - math.log(wmr - 20)), 0.0)
    return max(pr + rk, 0.0)


# Tiefe Humusschicht
def dc(prev, temp, rain, month):
    temp = max(temp, -2.8)
    pe = max((0.36 * (temp + 2.8) + DC_DAY[month - 1]) / 2, 0.0)
    if rain > 2.8:
        rw = 0.83 * rain - 1.27
        smi = 800 * math.exp(-prev / 400)
        prev = max(prev - 400 * math.log(1 + 3.937 * rw / smi), 0.0)
    return prev + pe


def isi(wind, ffmc_value):
    m = _moisture(ffmc_value)
    return 0.208 * math.exp(0.05039 * wind) * 91.9 * math.exp(-0.1386 * m) * (1 + m ** 5.31 / 4.93e7)


def bui(dmc_value, dc_value):
    if dmc_value <= 0.4 * dc_value:
        return 0.8 * dmc_value * dc_value / (dmc_value + 0.4 * dc_value) if dmc_value + dc_value > 0 else 0.0
    return max(dmc_value - (1 - 0.8 * dc_value / (dmc_value + 0.4 * dc_value)) * (0.92 + (0.0114 * dmc_value) ** 1.7), 0.0)


def fwi(isi_value, bui_value):
    if bui_value <= 80:
        bb = 0.1 * isi_value * (0.626 * bui_value ** 0.809 + 2)
    else:
        bb = 0.1 * isi_value * (1000 / (25 + 108.64 * math.exp(-0.023 * bui_value)))
    return math.exp(2.72 * (0.434 * math.log(bb)) ** 0.647) if bb > 1 else bb


# Alle Tage nacheinander
def run(days, start=None):
    # Pro Tag: month, temp, rh, wind, rain (Mittagswerte, Regen der letzten 24 Std.)
    s = dict(start or START)
    out = None
    for d in days:
        rh = min(max(d['rh'], 0.0), 100.0)
        s['ffmc'] = ffmc(s['ffmc'], d['temp'], rh, max(d['wind'], 0.0), max(d['rain'], 0.0))
        s['dmc'] = dmc(s['dmc'], d['temp'], rh, max(d['rain'], 0.0), d['month'])
        s['dc'] = dc(s['dc'], d['temp'], max(d['rain'], 0.0), d['month'])
        i, b = isi(max(d['wind'], 0.0), s['ffmc']), bui(s['dmc'], s['dc'])
        out = {**s, 'isi': i, 'bui': b, 'fwi': fwi(i, b)}
    return out


# Wie trocken im Vergleich zu normal
def dry_factor(codes, g_ffmc=0.0, g_bui=0.0):
    if not codes or (g_ffmc == 0 and g_bui == 0):
        return 1.0
    f = (_fine(codes['ffmc']) / _fine(FFMC_REF)) ** g_ffmc * (max(codes['bui'], 1.0) / BUI_REF) ** g_bui
    return min(max(f, FACTOR_MIN), FACTOR_MAX)


def _fine(ffmc_value):
    m = _moisture(ffmc_value)
    return 91.9 * math.exp(-0.1386 * m) * (1 + m ** 5.31 / 4.93e7)
