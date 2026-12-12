"""Weather from Open-Meteo (free, no API key). The HTTP fetch is injectable: tests pass canned JSON, never the network."""
from __future__ import annotations

from typing import Awaitable, Callable

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
Fetch = Callable[[str, dict], Awaitable[dict]]

# WMO weather codes -> (English, Mandarin)
WMO = {0: ("clear", "晴朗"), 1: ("mostly clear", "大致晴朗"), 2: ("partly cloudy", "多雲"), 3: ("overcast", "陰天"),
       45: ("foggy", "有霧"), 48: ("foggy", "有霧"), 51: ("light drizzle", "毛毛雨"), 53: ("drizzle", "毛毛雨"),
       55: ("heavy drizzle", "較大的毛毛雨"), 61: ("light rain", "小雨"), 63: ("rain", "下雨"), 65: ("heavy rain", "大雨"),
       66: ("freezing rain", "凍雨"), 67: ("freezing rain", "凍雨"), 71: ("light snow", "小雪"), 73: ("snow", "下雪"),
       75: ("heavy snow", "大雪"), 80: ("rain showers", "陣雨"), 81: ("rain showers", "陣雨"), 82: ("violent showers", "強陣雨"),
       95: ("thunderstorms", "雷雨"), 96: ("thunderstorms with hail", "雷雨夾冰雹"), 99: ("thunderstorms with hail", "雷雨夾冰雹")}


def describe(code, lang: str) -> str:
    en, zh = WMO.get(int(code) if code is not None else -1, ("mixed weather", "天氣多變"))
    return zh if lang == "zh" else en


async def httpx_fetch(url: str, params: dict) -> dict:
    import httpx  # imported lazily: it adds start-up time
    async with httpx.AsyncClient(timeout=8.0) as client:
        r = await client.get(url, params=params)
        r.raise_for_status()
        return r.json()


class WeatherService:
    """One forecast call per request (7 days daily + hourly), cached for 10 minutes per place."""

    def __init__(self, fetch: Fetch | None = None, clock: Callable[[], float] | None = None):
        import time
        self.fetch = fetch or httpx_fetch
        self.clock = clock or time.monotonic
        self._cache: dict[tuple, tuple[float, dict]] = {}

    async def forecast(self, lat: float, lon: float, tz: str) -> dict:
        key = (round(lat, 2), round(lon, 2), tz)
        hit = self._cache.get(key)
        if hit and self.clock() - hit[0] < 600:
            return hit[1]
        params = {"latitude": lat, "longitude": lon, "timezone": tz, "forecast_days": 7,
                  "current": "temperature_2m,weather_code,apparent_temperature",
                  "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,"
                           "sunrise,sunset,uv_index_max",
                  "hourly": "temperature_2m,precipitation_probability,weather_code"}
        data = await self.fetch(FORECAST_URL, params)
        self._cache[key] = (self.clock(), data)
        return data
