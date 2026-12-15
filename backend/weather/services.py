import json
import math
import time
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
WEATHERAPI_FORECAST_URL = "https://api.weatherapi.com/v1/forecast.json"
REQUEST_TIMEOUT_SECONDS = 15
WEATHER_CACHE_TTL_SECONDS = 900
MAX_429_RETRY_DELAY_SECONDS = 2.0
MAX_BATCH_SIZE = 50
KILOMETERS_PER_HOUR_TO_MILES_PER_HOUR = 0.621371192237334
MILLIMETERS_TO_INCHES = 1 / 25.4
CENTIMETERS_TO_INCHES = 1 / 2.54
WEATHER_SOURCE = "open-meteo"
WEATHERAPI_SOURCE = "weatherapi"
HOURLY_UNITS = {
    "wind_speed_10m": "km/h",
    "rain": "mm",
    "snowfall": "cm",
}


class WeatherProviderError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _unavailable_checkpoint(
    checkpoint: dict[str, Any],
    error_code: str,
    forecast_timestamp: str | None = None,
) -> dict[str, Any]:
    return {
        "checkpoint_id": checkpoint["checkpoint_id"],
        "sequence": checkpoint["sequence_number"],
        "latitude": checkpoint["latitude"],
        "longitude": checkpoint["longitude"],
        "estimated_arrival": checkpoint["estimated_arrival_datetime"].isoformat(),
        "forecast_timestamp": forecast_timestamp,
        "wind_mph": None,
        "rain_in_per_hour": None,
        "snow_in_per_hour": None,
        "weather_status": "unavailable",
        "weather_source": WEATHER_SOURCE,
        "weather_error": error_code,
    }


def _build_request(checkpoints: list[dict[str, Any]]) -> Request:
    latitude = ",".join(f"{item['latitude']:.8f}" for item in checkpoints)
    longitude = ",".join(f"{item['longitude']:.8f}" for item in checkpoints)
    query = urlencode(
        {
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "wind_speed_10m,rain,snowfall",
            "wind_speed_unit": "kmh",
            "precipitation_unit": "mm",
            "timezone": "UTC",
            "forecast_days": 16,
        }
    )
    return Request(
        f"{OPEN_METEO_FORECAST_URL}?{query}",
        headers={"Accept": "application/json"},
        method="GET",
    )


def _cache_key(checkpoint: dict[str, Any]) -> str:
    return f"open_meteo:{round(checkpoint['latitude'], 4):.4f}:{round(checkpoint['longitude'], 4):.4f}"


def _retry_delay_seconds(exc: HTTPError) -> float:
    retry_after = exc.headers.get("Retry-After") if exc.headers else None
    if retry_after:
        try:
            return min(MAX_429_RETRY_DELAY_SECONDS, max(0.1, float(retry_after)))
        except ValueError:
            pass
    return 1.0


def _request_forecasts(checkpoints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    request = _build_request(checkpoints)
    for attempt in range(2):
        try:
            with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                payload = json.loads(response.read().decode("utf-8"))
            break
        except HTTPError as exc:
            if exc.code == 429 and attempt == 0:
                time.sleep(_retry_delay_seconds(exc))
                continue
            code = "provider_rate_limited" if exc.code == 429 else "provider_http_error"
            message = (
                "The weather provider rate limit has been reached."
                if exc.code == 429
                else "The weather provider could not complete the request."
            )
            raise WeatherProviderError(code, message) from exc
        except TimeoutError as exc:
            raise WeatherProviderError(
                "provider_timeout", "The weather provider request timed out."
            ) from exc
        except URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise WeatherProviderError(
                    "provider_timeout", "The weather provider request timed out."
                ) from exc
            raise WeatherProviderError(
                "provider_unavailable",
                "The weather provider is temporarily unavailable.",
            ) from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WeatherProviderError(
                "provider_invalid_response",
                "The weather provider returned an invalid response.",
            ) from exc

    if isinstance(payload, dict):
        forecasts = [payload]
    elif isinstance(payload, list) and all(
        isinstance(item, dict) for item in payload
    ):
        forecasts = payload
    else:
        raise WeatherProviderError(
            "provider_invalid_response",
            "The weather provider returned an invalid response.",
        )

    if len(forecasts) != len(checkpoints):
        raise WeatherProviderError(
            "provider_invalid_response",
            "The weather provider returned an unexpected number of locations.",
        )
    return forecasts


def _fetch_forecasts(checkpoints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any] | None] = [None] * len(checkpoints)
    uncached: list[tuple[int, str, dict[str, Any]]] = []

    for index, checkpoint in enumerate(checkpoints):
        key = _cache_key(checkpoint)
        cached = cache.get(key)
        if isinstance(cached, dict):
            results[index] = cached
        else:
            uncached.append((index, key, checkpoint))

    if uncached:
        for start in range(0, len(uncached), MAX_BATCH_SIZE):
            batch = uncached[start : start + MAX_BATCH_SIZE]
            fetched = _request_forecasts([item[2] for item in batch])
            for (index, key, _), forecast in zip(batch, fetched):
                cache.set(key, forecast, WEATHER_CACHE_TTL_SECONDS)
                results[index] = forecast

    return [item for item in results if item is not None]


def _parse_forecast_times(times: Any) -> list[datetime] | None:
    if not isinstance(times, list):
        return None

    parsed_times = []
    for value in times:
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        else:
            parsed = parsed.astimezone(timezone.utc)
        parsed_times.append(parsed)
    return parsed_times


def _hourly_value(hourly: dict[str, Any], name: str, index: int) -> float | None:
    values = hourly.get(name)
    if not isinstance(values, list) or index >= len(values):
        return None
    value = values[index]
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
    ):
        return None
    try:
        numeric_value = float(value)
    except OverflowError:
        return None
    return numeric_value if math.isfinite(numeric_value) else None


def _weather_for_checkpoint(
    checkpoint: dict[str, Any], forecast: dict[str, Any]
) -> dict[str, Any]:
    hourly = forecast.get("hourly")
    units = forecast.get("hourly_units")
    if not isinstance(hourly, dict) or not isinstance(units, dict):
        return _unavailable_checkpoint(checkpoint, "provider_invalid_response")
    if any(units.get(name) != unit for name, unit in HOURLY_UNITS.items()):
        return _unavailable_checkpoint(checkpoint, "provider_invalid_response")

    times = _parse_forecast_times(hourly.get("time"))
    if times is None:
        return _unavailable_checkpoint(checkpoint, "provider_invalid_response")

    arrival_utc = checkpoint["estimated_arrival_datetime"].astimezone(timezone.utc)
    forecast_hour = arrival_utc.replace(minute=0, second=0, microsecond=0)
    try:
        index = times.index(forecast_hour)
    except ValueError:
        return _unavailable_checkpoint(checkpoint, "forecast_unavailable")

    wind_kmh = _hourly_value(hourly, "wind_speed_10m", index)
    rain_mm = _hourly_value(hourly, "rain", index)
    snow_cm = _hourly_value(hourly, "snowfall", index)
    wind_mph = (
        round(wind_kmh * KILOMETERS_PER_HOUR_TO_MILES_PER_HOUR, 2)
        if wind_kmh is not None
        else None
    )
    rain_inches = (
        round(rain_mm * MILLIMETERS_TO_INCHES, 4)
        if rain_mm is not None
        else None
    )
    snow_inches = (
        round(snow_cm * CENTIMETERS_TO_INCHES, 4)
        if snow_cm is not None
        else None
    )
    weather_available = all(
        value is not None for value in (wind_mph, rain_inches, snow_inches)
    )
    return {
        "checkpoint_id": checkpoint["checkpoint_id"],
        "sequence": checkpoint["sequence_number"],
        "latitude": checkpoint["latitude"],
        "longitude": checkpoint["longitude"],
        "estimated_arrival": checkpoint["estimated_arrival_datetime"].isoformat(),
        "forecast_timestamp": forecast_hour.isoformat(),
        "wind_mph": wind_mph,
        "rain_in_per_hour": rain_inches,
        "snow_in_per_hour": snow_inches,
        "weather_status": "available" if weather_available else "unavailable",
        "weather_source": WEATHER_SOURCE,
        "weather_error": None if weather_available else "missing_hourly_value",
    }


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        numeric_value = float(value)
    except OverflowError:
        return None
    return numeric_value if math.isfinite(numeric_value) else None


def _weatherapi_cache_key(checkpoint: dict[str, Any]) -> str:
    return f"weatherapi:{round(checkpoint['latitude'], 4):.4f}:{round(checkpoint['longitude'], 4):.4f}"


def _fetch_weatherapi_forecast(
    checkpoint: dict[str, Any], api_key: str
) -> dict[str, Any]:
    key = _weatherapi_cache_key(checkpoint)
    cached = cache.get(key)
    if isinstance(cached, dict):
        return cached

    query = urlencode(
        {
            "key": api_key,
            "q": f"{checkpoint['latitude']:.6f},{checkpoint['longitude']:.6f}",
            "days": 3,
            "aqi": "no",
            "alerts": "no",
        }
    )
    request = Request(
        f"{WEATHERAPI_FORECAST_URL}?{query}",
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 429:
            raise WeatherProviderError(
                "provider_rate_limited",
                "The weather provider rate limit has been reached.",
            ) from exc
        if 500 <= exc.code < 600:
            raise WeatherProviderError(
                "provider_http_error",
                "The weather provider could not complete the request.",
            ) from exc
        raise WeatherProviderError(
            "provider_request_rejected",
            "The weather provider rejected the request.",
        ) from exc
    except TimeoutError as exc:
        raise WeatherProviderError(
            "provider_timeout", "The weather provider request timed out."
        ) from exc
    except URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise WeatherProviderError(
                "provider_timeout", "The weather provider request timed out."
            ) from exc
        raise WeatherProviderError(
            "provider_unavailable",
            "The weather provider is temporarily unavailable.",
        ) from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WeatherProviderError(
            "provider_invalid_response",
            "The weather provider returned an invalid response.",
        ) from exc

    if not isinstance(payload, dict):
        raise WeatherProviderError(
            "provider_invalid_response",
            "The weather provider returned an invalid response.",
        )
    cache.set(key, payload, WEATHER_CACHE_TTL_SECONDS)
    return payload


def _weather_for_checkpoint_weatherapi(
    checkpoint: dict[str, Any], payload: dict[str, Any]
) -> dict[str, Any]:
    forecast = payload.get("forecast")
    days = forecast.get("forecastday") if isinstance(forecast, dict) else None
    if not isinstance(days, list):
        return {
            **_unavailable_checkpoint(checkpoint, "provider_invalid_response"),
            "weather_source": WEATHERAPI_SOURCE,
        }

    arrival_utc = checkpoint["estimated_arrival_datetime"].astimezone(timezone.utc)
    forecast_hour = arrival_utc.replace(minute=0, second=0, microsecond=0)
    target_epoch = int(forecast_hour.timestamp())

    matched_hour = None
    for day in days:
        hours = day.get("hour") if isinstance(day, dict) else None
        if not isinstance(hours, list):
            continue
        for hour_item in hours:
            if isinstance(hour_item, dict) and hour_item.get("time_epoch") == target_epoch:
                matched_hour = hour_item
                break
        if matched_hour is not None:
            break

    if matched_hour is None:
        return {
            **_unavailable_checkpoint(checkpoint, "forecast_unavailable"),
            "weather_source": WEATHERAPI_SOURCE,
        }

    wind_mph = _finite_number(matched_hour.get("wind_mph"))
    rain_inches = _finite_number(matched_hour.get("precip_in"))
    snow_cm = _finite_number(matched_hour.get("snow_cm"))
    snow_inches = (
        round(snow_cm * CENTIMETERS_TO_INCHES, 4)
        if snow_cm is not None
        else None
    )
    if wind_mph is not None:
        wind_mph = round(wind_mph, 2)
    if rain_inches is not None:
        rain_inches = round(rain_inches, 4)

    weather_available = all(
        value is not None for value in (wind_mph, rain_inches, snow_inches)
    )
    return {
        "checkpoint_id": checkpoint["checkpoint_id"],
        "sequence": checkpoint["sequence_number"],
        "latitude": checkpoint["latitude"],
        "longitude": checkpoint["longitude"],
        "estimated_arrival": checkpoint["estimated_arrival_datetime"].isoformat(),
        "forecast_timestamp": forecast_hour.isoformat(),
        "wind_mph": wind_mph,
        "rain_in_per_hour": rain_inches,
        "snow_in_per_hour": snow_inches,
        "weather_status": "available" if weather_available else "unavailable",
        "weather_source": WEATHERAPI_SOURCE,
        "weather_error": None if weather_available else "missing_hourly_value",
    }


def _should_fallback_to_open_meteo(error_code: str) -> bool:
    return error_code in {
        "provider_rate_limited",
        "provider_http_error",
        "provider_timeout",
        "provider_unavailable",
    }


def get_checkpoint_weather(
    checkpoints: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    weatherapi_key = getattr(settings, "WEATHERAPI_KEY", "").strip()
    if weatherapi_key:
        results: list[dict[str, Any] | None] = [None] * len(checkpoints)
        fallback_indices: list[int] = []
        for index, checkpoint in enumerate(checkpoints):
            try:
                payload = _fetch_weatherapi_forecast(checkpoint, weatherapi_key)
                results[index] = _weather_for_checkpoint_weatherapi(checkpoint, payload)
            except WeatherProviderError as error:
                if _should_fallback_to_open_meteo(error.code):
                    fallback_indices.append(index)
                else:
                    results[index] = {
                        **_unavailable_checkpoint(checkpoint, error.code),
                        "weather_source": WEATHERAPI_SOURCE,
                    }

        if fallback_indices:
            fallback_checkpoints = [checkpoints[i] for i in fallback_indices]
            try:
                forecasts = _fetch_forecasts(fallback_checkpoints)
                for index, checkpoint, forecast in zip(
                    fallback_indices, fallback_checkpoints, forecasts
                ):
                    results[index] = _weather_for_checkpoint(checkpoint, forecast)
            except WeatherProviderError as error:
                for index, checkpoint in zip(fallback_indices, fallback_checkpoints):
                    results[index] = _unavailable_checkpoint(checkpoint, error.code)

        return [item for item in results if item is not None]

    try:
        forecasts = _fetch_forecasts(checkpoints)
    except WeatherProviderError as error:
        return [
            _unavailable_checkpoint(checkpoint, error.code)
            for checkpoint in checkpoints
        ]

    return [
        _weather_for_checkpoint(checkpoint, forecast)
        for checkpoint, forecast in zip(checkpoints, forecasts)
    ]
