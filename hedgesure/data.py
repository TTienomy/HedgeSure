"""Public-data acquisition and explicitly synthetic offline demonstration data."""
import csv
import io
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
START = date(2010, 1, 1)
END = date(2026, 1, 16)  # buffer for January settlement of December policies
LOCATIONS = {
    "Cologne": (50.9375, 6.9603),
    "Bonn": (50.7374, 7.0982),
    "Aachen": (50.7753, 6.0839),
    "Paris": (48.8566, 2.3522),
    "Dublin": (53.3498, -6.2603),
    "Miami": (25.7617, -80.1918),
    "Houston": (29.7604, -95.3698),
}

TIMEZONES = {"Paris":"Europe/Paris","Dublin":"Europe/Dublin",
             "Miami":"America/New_York","Houston":"America/Chicago"}
DEFAULT_CURRENCY = {loc: ("USD" if loc in ("Miami","Houston") else "EUR") for loc in LOCATIONS}

def days(start, end):
    for i in range((end - start).days + 1):
        yield start + timedelta(days=i)


def download_text(url):
    request = Request(url, headers={"User-Agent": "HedgeSure-research/1.0"})
    with urlopen(request, timeout=90) as response:
        return response.read().decode("utf-8-sig")


def ecb(series, start=START, end=END):
    url = "https://data-api.ecb.europa.eu/service/data/EXR/" + series + "?" + urlencode({
        "startPeriod": start.isoformat(), "endPeriod": end.isoformat(), "format": "csvdata"
    })
    rows = {}
    for r in csv.DictReader(io.StringIO(download_text(url))):
        try:
            value = float(r["OBS_VALUE"])
            if math.isfinite(value) and value > 0:
                rows[r["TIME_PERIOD"]] = value
        except (ValueError, KeyError, TypeError):
            continue
    if len(rows) < 100:
        raise RuntimeError(f"ECB returned too few usable observations for {series}")
    return rows, url


def weather(location, start=START, end=END):
    lat, lon = LOCATIONS[location]
    url = "https://archive-api.open-meteo.com/v1/archive?" + urlencode({
        "latitude": lat, "longitude": lon, "start_date": start.isoformat(),
        "end_date": end.isoformat(), "daily": "precipitation_sum",
        "timezone": TIMEZONES.get(location,"Europe/Berlin"), "models": "era5"
    })
    payload = json.loads(download_text(url))
    daily = payload["daily"]
    result = {t: float(v) for t, v in zip(daily["time"], daily["precipitation_sum"])
              if v is not None and math.isfinite(float(v)) and float(v) >= 0}
    if len(result) < 100:
        raise RuntimeError("Weather API returned too few usable observations")
    return result, url


def download_real(location="Cologne"):
    """No fallback: a failed fetch never silently creates synthetic 'real' data."""
    if location not in LOCATIONS:
        raise ValueError("Unknown location")
    eur_gbp, fx_url = ecb("D.GBP.EUR.SP00.A")
    eur_usd, usd_url = ecb("D.USD.EUR.SP00.A")
    rain, weather_url = weather(location)
    gbp_usd = {d: v / eur_usd[d] for d, v in eur_gbp.items() if d in eur_usd}
    result = {
        "source": "real", "location": location, "rain": rain, "gbp_per_eur": eur_gbp,
        "gbp_per_usd": gbp_usd,
        "provenance": {"weather": weather_url, "eur_gbp": fx_url, "eur_usd": usd_url,
                       "weather_type": "ERA5 reanalysis, not a historical forecast",
                       "fx_type": "ECB reference spot rates, not executable quotes"}
    }
    DATA.mkdir(exist_ok=True)
    target = DATA / f"real_{location}.json"
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    temp.replace(target)
    return target


def synthetic(location="Cologne", end=END):
    """Seeded, artificial series: independent rain and FX inventions, not calibration."""
    if location not in LOCATIONS:
        raise ValueError("Unknown location")
    rng = random.Random(20261222 + list(LOCATIONS).index(location))
    rain, eur, usd = {}, {}, {}
    x, y = math.log(.85), math.log(.76)
    wet = 0.0
    for d in days(START, end):
        wet = .72 * wet + rng.gauss(0, .8)
        seasonal = .5 * math.cos(2*math.pi*(d.timetuple().tm_yday-20)/365.25)
        probability = min(.87, max(.12, .44 + .15*wet + .1*seasonal))
        rain[d.isoformat()] = round(rng.gammavariate(1.2, 5.0*math.exp(.22*wet))
                                          if rng.random() < probability else 0, 3)
        if d.weekday() < 5:
            x += .01*(math.log(.85)-x) + rng.gauss(0, .004)
            y += .01*(math.log(.76)-y) + rng.gauss(0, .005)
            eur[d.isoformat()], usd[d.isoformat()] = math.exp(x), math.exp(y)
    return {"source": "demo", "location": location, "rain": rain,
            "gbp_per_eur": eur, "gbp_per_usd": usd,
            "provenance": {"warning": "SYNTHETIC rain and FX; not market or weather evidence",
                           "seed": 20261222 + list(LOCATIONS).index(location)}}


def load(source, location):
    if source == "demo":
        return synthetic(location)
    if source != "real":
        raise ValueError("source must be demo or real")
    path = DATA / f"real_{location}.json"
    if not path.exists():
        raise FileNotFoundError(f"Real data unavailable. Run: python3 run.py download --location {location}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("source") != "real" or payload.get("location") != location:
        raise ValueError("Unexpected data provenance")
    return payload
