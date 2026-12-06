"""Daily climate extremes and measured-model air quality from Open-Meteo.

PangeAI has climate rasters (hot days at 28 km, cooling degree days) but no daily
series and no air quality (its air_quality layer is listed unavailable). Both
adapters ask Open-Meteo for one point, the centre of the project bbox, rounded to
four decimals so the request, and with it the receipt, is stable.

``OpenMeteoAdapter`` reads the ERA5 reanalysis (archive API) for 1995-01-01 to
2024-12-31, thirty full years, and derives:

- ``climate.tmax.record_c``: the highest daily maximum temperature, with its date.
- ``climate.tmax.p99_c``: the 99th percentile of the daily maxima (linear
  interpolation between order statistics).
- ``climate.days_over_35c.per_year``: days with a maximum above 35 C, divided by the
  number of years.
- ``climate.tropical_nights.per_year``: days with a minimum of 20 C or more, per year.
- ``climate.heatwave_days.per_year``: days that belong to a run of three or more
  consecutive days whose maximum is at or above the 95th percentile of all June to
  August maxima of the period, per year.
- ``climate.period``: the period as text.

``AirQualityAdapter`` reads the CAMS model through the air-quality API for the last
92 days, hourly PM2.5, PM10, NO2 and ozone, and derives the period means and the
number of days whose PM2.5 daily mean exceeds 15 ug/m3, the WHO 2021 24-hour
guideline. A daily mean needs at least 18 of 24 hourly values.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import date
from typing import Any

from .base import AdapterResult, AssetOut, Context, source_number
from .fetch import FetchError, SourceReceipt

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
LICENSE = "CC-BY-4.0"
CLIMATE_ATTRIBUTION = "Weather data by Open-Meteo.com (ERA5, Copernicus Climate Change Service)"
AIR_ATTRIBUTION = "Air quality data by Open-Meteo.com (CAMS, Copernicus Atmosphere Monitoring Service)"
START = "1995-01-01"
END = "2024-12-31"
WHO_PM25_24H = 15.0
MIN_HOURS_PER_DAY = 18


def bbox_centre(bbox: list[float]) -> tuple[float, float]:
    """(lat, lon) of the bbox centre, rounded to 4 decimals (about 11 m)."""
    w, s, e, n = bbox
    return round((s + n) / 2, 4), round((w + e) / 2, 4)


def percentile(values: list[float], q: float) -> float:
    """q in [0, 100], linear interpolation between order statistics (numpy's default)."""
    v = sorted(values)
    if not v:
        raise ValueError("percentile of an empty list")
    pos = (len(v) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def _json(raw: bytes, source: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise FetchError(f"{source}: answer is not JSON: {exc}") from None
    if data.get("error"):
        raise FetchError(f"{source}: {data.get('reason', 'error')}")
    return data


# ---------------------------------------------------------------- climate

def climate_stats(times: list[str], tmax: list[float | None], tmin: list[float | None]) -> dict[str, Any]:
    """The climate numbers of a daily series. Days with a missing value are left out of
    the statistics that need that value."""
    days = [(date.fromisoformat(t), hi, lo) for t, hi, lo in zip(times, tmax, tmin)]
    years = sorted({d.year for d, _, _ in days})
    n_years = len(years) or 1
    hi_days = [(d, hi) for d, hi, _ in days if hi is not None]
    if not hi_days:
        raise ValueError("no daily maximum temperatures in the series")
    rec_day, rec = max(hi_days, key=lambda t: t[1])
    p99 = percentile([hi for _, hi in hi_days], 99)
    over35 = sum(1 for _, hi in hi_days if hi > 35.0)
    tropical = sum(1 for _, _, lo in days if lo is not None and lo >= 20.0)
    summer = [hi for d, hi in hi_days if d.month in (6, 7, 8)]
    threshold = percentile(summer, 95) if summer else math.inf
    heat = heatwave_days(days, threshold)
    return {
        "first": days[0][0].isoformat(),
        "last": days[-1][0].isoformat(),
        "years": n_years,
        "record_c": rec,
        "record_date": rec_day.isoformat(),
        "p99_c": round(p99, 1),
        "days_over_35c_per_year": round(over35 / n_years, 1),
        "tropical_nights_per_year": round(tropical / n_years, 1),
        "heatwave_threshold_c": round(threshold, 1),
        "heatwave_days_per_year": round(heat / n_years, 1),
    }


def heatwave_days(days: list[tuple[date, float | None, Any]], threshold: float) -> int:
    """Days in runs of at least 3 consecutive calendar days with tmax >= threshold."""
    total = run = 0
    prev: date | None = None
    for d, hi, _ in days:
        hot = hi is not None and hi >= threshold
        continues = hot and run > 0 and prev is not None and (d - prev).days == 1
        if not continues:
            if run >= 3:
                total += run
            run = 0
        if hot:
            run += 1
        prev = d
    if run >= 3:
        total += run
    return total


class OpenMeteoAdapter:
    """ERA5 daily temperature extremes at the bbox centre (Open-Meteo archive API)."""

    key = "open-meteo"
    title = "Open-Meteo ERA5 daily climate"
    replaces: tuple[str, ...] = ()

    def run(self, ctx: Context) -> AdapterResult:
        result = AdapterResult()
        lat, lon = bbox_centre(ctx.bbox)
        params = {"latitude": lat, "longitude": lon, "start_date": START, "end_date": END,
                  "daily": "temperature_2m_max,temperature_2m_min,apparent_temperature_max",
                  "timezone": "auto"}
        try:
            raw, receipt = ctx.fetcher.fetch(
                "open-meteo-archive", "archive", ARCHIVE_URL, params=params, license=LICENSE,
                attribution=CLIMATE_ATTRIBUTION, name="era5_daily.json",
                summary=f"ERA5 daily temperatures {START} to {END} at {lat},{lon}")
            data = _json(raw, "open-meteo-archive")
            daily = data["daily"]
            times = daily["time"]
            tmax, tmin = daily["temperature_2m_max"], daily["temperature_2m_min"]
            stats = climate_stats(times, tmax, tmin)
        except (FetchError, KeyError, ValueError) as exc:
            result.skipped.append(f"climate.openmeteo: {exc}")
            return result
        result.receipts.append(receipt)

        ctx.workdir.mkdir(parents=True, exist_ok=True)
        path = ctx.workdir / "climate.openmeteo.json"
        path.write_text(json.dumps({
            "source": "Open-Meteo archive API (ERA5)", "latitude": lat, "longitude": lon,
            "grid_latitude": data.get("latitude"), "grid_longitude": data.get("longitude"),
            "elevation_m": data.get("elevation"), "timezone": data.get("timezone"),
            "daily": {"time": times, "temperature_2m_max": tmax, "temperature_2m_min": tmin,
                      "apparent_temperature_max": daily.get("apparent_temperature_max")},
            "stats": stats,
        }, separators=(",", ":")), encoding="utf-8")
        result.assets.append(AssetOut(
            key="climate.openmeteo", kind="json", title="ERA5 daily temperatures (Open-Meteo)", path=path,
            media_type="application/json", receipt_ids=[receipt.call_id],
            meta={"latitude": lat, "longitude": lon, "first": stats["first"], "last": stats["last"]}))

        period = f"{stats['first']} to {stats['last']}"
        where = f"at {lat}, {lon} (centre of the {ctx.name} bbox), ERA5 reanalysis through Open-Meteo, {period}"
        pid = ctx.project_id
        n = result.numbers
        n.append(source_number(pid, "climate.tmax.record_c", stats["record_c"], "C",
                               f"Highest daily maximum temperature {where}: {stats['record_c']} C on "
                               f"{stats['record_date']}.", [receipt], "maximum of daily temperature_2m_max"))
        n.append(source_number(pid, "climate.tmax.p99_c", stats["p99_c"], "C",
                               f"99th percentile of the daily maximum temperature {where}: {stats['p99_c']} C.",
                               [receipt], "99th percentile, linear interpolation"))
        n.append(source_number(pid, "climate.days_over_35c.per_year", stats["days_over_35c_per_year"], "days/year",
                               f"Days with a maximum temperature above 35 C {where}: "
                               f"{stats['days_over_35c_per_year']} per year on average over {stats['years']} years.",
                               [receipt], "count of days with tmax > 35 C divided by years"))
        n.append(source_number(pid, "climate.tropical_nights.per_year", stats["tropical_nights_per_year"],
                               "nights/year",
                               f"Tropical nights (daily minimum of 20 C or more) {where}: "
                               f"{stats['tropical_nights_per_year']} per year on average.",
                               [receipt], "count of days with tmin >= 20 C divided by years"))
        n.append(source_number(pid, "climate.heatwave_days.per_year", stats["heatwave_days_per_year"], "days/year",
                               f"Heatwave days {where}: {stats['heatwave_days_per_year']} per year on average. A "
                               f"heatwave day belongs to a run of at least 3 consecutive days with a maximum at or "
                               f"above {stats['heatwave_threshold_c']} C, the 95th percentile of the June to August "
                               f"maxima of the period.", [receipt],
                               "runs of >= 3 days with tmax >= JJA 95th percentile, divided by years"))
        n.append(source_number(pid, "climate.period", period, "",
                               f"The climate numbers from Open-Meteo cover {period} ({stats['years']} years) of ERA5 "
                               f"daily data at {lat}, {lon}.", [receipt], "period of the daily series"))
        return result


# ---------------------------------------------------------------- air quality

AIR_VARS = [("pm2_5", "pm2_5", "PM2.5"), ("pm10", "pm10", "PM10"), ("nitrogen_dioxide", "no2", "NO2"),
            ("ozone", "o3", "ozone")]


def daily_means(times: list[str], values: list[float | None]) -> dict[str, float]:
    """Mean per local day of an hourly series; days with fewer than 18 values are left out."""
    by_day: dict[str, list[float]] = defaultdict(list)
    for t, v in zip(times, values):
        if v is not None:
            by_day[t[:10]].append(v)
    return {d: sum(vs) / len(vs) for d, vs in sorted(by_day.items()) if len(vs) >= MIN_HOURS_PER_DAY}


def air_stats(hourly: dict[str, list[Any]]) -> dict[str, Any]:
    times = hourly["time"]
    out: dict[str, Any] = {"first": times[0][:10], "last": times[-1][:10], "means": {}, "daily": {}}
    days = sorted({t[:10] for t in times})
    out["daily"]["time"] = days
    for var, short, _ in AIR_VARS:
        vals = [v for v in hourly.get(var, []) if v is not None]
        out["means"][short] = round(sum(vals) / len(vals), 1) if vals else None
        dm = daily_means(times, hourly.get(var, []))
        out["daily"][var] = [round(dm[d], 2) if d in dm else None for d in days]
    pm = daily_means(times, hourly.get("pm2_5", []))
    out["pm2_5_days_over_who"] = sum(1 for v in pm.values() if v > WHO_PM25_24H)
    out["pm2_5_days_counted"] = len(pm)
    return out


class AirQualityAdapter:
    """CAMS air quality for the last 92 days at the bbox centre (Open-Meteo air-quality API)."""

    key = "open-meteo-air"
    title = "Open-Meteo CAMS air quality"
    replaces: tuple[str, ...] = ("air_quality",)

    def __init__(self, today=None) -> None:
        # Explicit dates instead of past_days, so a logged answer is only replayed for the
        # same 92-day window and a later import fetches newer data.
        self.today = today

    def run(self, ctx: Context) -> AdapterResult:
        import datetime as _dt

        result = AdapterResult()
        lat, lon = bbox_centre(ctx.bbox)
        end = (self.today or _dt.datetime.now(_dt.timezone.utc).date()) - _dt.timedelta(days=1)
        start = end - _dt.timedelta(days=91)
        params = {"latitude": lat, "longitude": lon, "hourly": "pm2_5,pm10,nitrogen_dioxide,ozone",
                  "start_date": start.isoformat(), "end_date": end.isoformat(), "timezone": "auto"}
        try:
            raw, receipt = ctx.fetcher.fetch(
                "open-meteo-air", "air-quality", AIR_URL, params=params, license=LICENSE,
                attribution=AIR_ATTRIBUTION, name="cams_hourly.json",
                summary=f"CAMS hourly air quality, last 92 days at {lat},{lon}")
            data = _json(raw, "open-meteo-air")
            stats = air_stats(data["hourly"])
        except (FetchError, KeyError, ValueError, IndexError) as exc:
            result.skipped.append(f"air.openmeteo: {exc}")
            return result
        result.receipts.append(receipt)

        ctx.workdir.mkdir(parents=True, exist_ok=True)
        path = ctx.workdir / "air.openmeteo.json"
        path.write_text(json.dumps({
            "source": "Open-Meteo air-quality API (CAMS)", "latitude": lat, "longitude": lon,
            "units": data.get("hourly_units"), "daily_means": stats["daily"], "means": stats["means"],
        }, separators=(",", ":")), encoding="utf-8")
        result.assets.append(AssetOut(
            key="air.openmeteo", kind="json", title="Daily mean air quality (Open-Meteo, CAMS)", path=path,
            media_type="application/json", receipt_ids=[receipt.call_id],
            meta={"latitude": lat, "longitude": lon, "first": stats["first"], "last": stats["last"]}))

        period = f"{stats['first']} to {stats['last']}"
        where = f"at {lat}, {lon} (centre of the {ctx.name} bbox), CAMS model through Open-Meteo, {period}"
        for _, short, label in AIR_VARS:
            v = stats["means"][short]
            if v is None:
                continue
            result.numbers.append(source_number(
                ctx.project_id, f"air.{short}.mean_ugm3", v, "ug/m3",
                f"Mean {label} concentration {where}: {v} ug/m3.", [receipt], "mean of hourly values"))
        d = stats["pm2_5_days_over_who"]
        result.numbers.append(source_number(
            ctx.project_id, "air.pm2_5.days_over_who_15", d, "days",
            f"Days with a PM2.5 daily mean above 15 ug/m3 (WHO 2021 24-hour guideline) {where}: {d} of "
            f"{stats['pm2_5_days_counted']} days with at least {MIN_HOURS_PER_DAY} hourly values.",
            [receipt], "count of daily means > 15 ug/m3"))
        return result
