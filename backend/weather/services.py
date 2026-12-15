import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
WEATHERAPI_FORECAST_URL = "https://api.weatherapi.com/v1/forecast.json"
OPENWEATHER_FORECAST_URL = "https://api.openweathermap.org/data/2.5/forecast"
REQUEST_TIMEOUT_SECONDS = 15
WEATHER_CACHE_TTL_SECONDS = 900
MAX_429_RETRY_DELAY_SECONDS = 2.0
MAX_BATCH_SIZE = 50
MAX_FETCH_WORKERS = 6
WEATHERAPI_MAX_HOUR_DIFF_SECONDS = 1800
OPENWEATHER_MAX_DIFF_SECONDS = 5400
OPENWEATHER_BUCKET_SECONDS = 10800
KILOMETERS_PER_HOUR_TO_MILES_PER_HOUR = 0.621371192237334
MILLIMETERS_TO_INCHES = 1 / 25.4
CENTIMETERS_TO_INCHES = 1 / 2.54
WEATHER_SOURCE = "open-meteo"
WEATHERAPI_SOURCE = "weatherapi"
OPENWEATHER_SOURCE = "openweathermap"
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
    return f"weatherapi:{round(checkpoint['latitude'], 2):.2f}:{round(checkpoint['longitude'], 2):.2f}"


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
    arrival_epoch = int(arrival_utc.timestamp())

    matched_hour = None
    matched_epoch = None
    nearest_hour = None
    nearest_epoch = None
    nearest_diff = None
    for day in days:
        hours = day.get("hour") if isinstance(day, dict) else None
        if not isinstance(hours, list):
            continue
        for hour_item in hours:
            if not isinstance(hour_item, dict):
                continue
            raw_epoch = hour_item.get("time_epoch")
            if isinstance(raw_epoch, bool) or not isinstance(raw_epoch, (int, float)):
                continue
            item_epoch = int(raw_epoch)
            if item_epoch == target_epoch:
                matched_hour = hour_item
                matched_epoch = item_epoch
                break
            diff = abs(item_epoch - arrival_epoch)
            if diff <= WEATHERAPI_MAX_HOUR_DIFF_SECONDS and (
                nearest_diff is None or diff < nearest_diff
            ):
                nearest_diff = diff
                nearest_hour = hour_item
                nearest_epoch = item_epoch
        if matched_hour is not None:
            break

    if matched_hour is None and nearest_hour is not None:
        matched_hour = nearest_hour
        matched_epoch = nearest_epoch

    if matched_hour is None or matched_epoch is None:
        return {
            **_unavailable_checkpoint(checkpoint, "forecast_unavailable"),
            "weather_source": WEATHERAPI_SOURCE,
        }

    matched_timestamp = datetime.fromtimestamp(matched_epoch, tz=timezone.utc).isoformat()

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
        "forecast_timestamp": matched_timestamp,
        "wind_mph": wind_mph,
        "rain_in_per_hour": rain_inches,
        "snow_in_per_hour": snow_inches,
        "weather_status": "available" if weather_available else "unavailable",
        "weather_source": WEATHERAPI_SOURCE,
        "weather_error": None if weather_available else "missing_hourly_value",
    }


def _openweather_cache_key(checkpoint: dict[str, Any]) -> str:
    return f"openweather:{round(checkpoint['latitude'], 2):.2f}:{round(checkpoint['longitude'], 2):.2f}"


def _fetch_openweather_forecast(
    checkpoint: dict[str, Any], api_key: str
) -> dict[str, Any]:
    key = _openweather_cache_key(checkpoint)
    cached = cache.get(key)
    if isinstance(cached, dict):
        return cached

    query = urlencode(
        {
            "lat": f"{checkpoint['latitude']:.6f}",
            "lon": f"{checkpoint['longitude']:.6f}",
            "appid": api_key,
            "units": "imperial",
        }
    )
    request = Request(
        f"{OPENWEATHER_FORECAST_URL}?{query}",
        headers={"Accept": "application/json"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        code = "provider_rate_limited" if exc.code == 429 else "provider_http_error"
        raise WeatherProviderError(code, "OpenWeatherMap request failed.") from exc
    except TimeoutError as exc:
        raise WeatherProviderError("provider_timeout", "OpenWeatherMap timed out.") from exc
    except URLError as exc:
        raise WeatherProviderError("provider_unavailable", "OpenWeatherMap unavailable.") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WeatherProviderError("provider_invalid_response", "Invalid OpenWeatherMap response.") from exc

    if not isinstance(payload, dict):
        raise WeatherProviderError("provider_invalid_response", "Invalid OpenWeatherMap response.")
    cache.set(key, payload, WEATHER_CACHE_TTL_SECONDS)
    return payload


def _weather_for_checkpoint_openweather(
    checkpoint: dict[str, Any], payload: dict[str, Any]
) -> dict[str, Any]:
    entries = payload.get("list")
    if not isinstance(entries, list) or not entries:
        return {
            **_unavailable_checkpoint(checkpoint, "provider_invalid_response"),
            "weather_source": OPENWEATHER_SOURCE,
        }

    arrival_utc = checkpoint["estimated_arrival_datetime"].astimezone(timezone.utc)
    forecast_hour = arrival_utc.replace(minute=0, second=0, microsecond=0)
    target_epoch = int(forecast_hour.timestamp())

    best_entry = None
    best_diff = None
    earliest_entry = None
    earliest_dt = None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_dt = entry.get("dt")
        if isinstance(raw_dt, bool) or not isinstance(raw_dt, (int, float)):
            continue
        entry_dt = int(raw_dt)
        if earliest_dt is None or entry_dt < earliest_dt:
            earliest_dt = entry_dt
            earliest_entry = entry
        diff = abs(entry_dt - target_epoch)
        if diff <= OPENWEATHER_MAX_DIFF_SECONDS and (
            best_diff is None or diff < best_diff
        ):
            best_diff = diff
            best_entry = entry

    # OpenWeatherMap 3-hour entries represent the preceding 3-hour window
    # (e.g. a 15:00Z entry covers 12:00Z-15:00Z). Match the earliest slot when
    # the arrival hour falls inside that leading window.
    if (
        best_entry is None
        and earliest_entry is not None
        and earliest_dt is not None
        and 0 <= earliest_dt - target_epoch <= OPENWEATHER_BUCKET_SECONDS
    ):
        best_entry = earliest_entry

    if best_entry is None:
        return {
            **_unavailable_checkpoint(checkpoint, "forecast_unavailable"),
            "weather_source": OPENWEATHER_SOURCE,
        }

    wind_obj = best_entry.get("wind") if isinstance(best_entry.get("wind"), dict) else {}
    wind_mph = _finite_number(wind_obj.get("speed"))
    if wind_mph is not None:
        wind_mph = round(wind_mph, 2)

    rain_obj = best_entry.get("rain") if isinstance(best_entry.get("rain"), dict) else {}
    snow_obj = best_entry.get("snow") if isinstance(best_entry.get("snow"), dict) else {}
    rain_3h_mm = _finite_number(rain_obj.get("3h")) if "3h" in rain_obj else 0.0
    snow_3h_mm = _finite_number(snow_obj.get("3h")) if "3h" in snow_obj else 0.0
    rain_inches = round((rain_3h_mm / 3.0) * MILLIMETERS_TO_INCHES, 4) if rain_3h_mm is not None else None
    snow_inches = round((snow_3h_mm / 3.0) * MILLIMETERS_TO_INCHES, 4) if snow_3h_mm is not None else None

    weather_available = all(
        value is not None for value in (wind_mph, rain_inches, snow_inches)
    )
    matched_ts = datetime.fromtimestamp(int(best_entry["dt"]), tz=timezone.utc).isoformat()
    return {
        "checkpoint_id": checkpoint["checkpoint_id"],
        "sequence": checkpoint["sequence_number"],
        "latitude": checkpoint["latitude"],
        "longitude": checkpoint["longitude"],
        "estimated_arrival": checkpoint["estimated_arrival_datetime"].isoformat(),
        "forecast_timestamp": matched_ts,
        "wind_mph": wind_mph,
        "rain_in_per_hour": rain_inches,
        "snow_in_per_hour": snow_inches,
        "weather_status": "available" if weather_available else "unavailable",
        "weather_source": OPENWEATHER_SOURCE,
        "weather_error": None if weather_available else "missing_hourly_value",
    }


def _should_fallback_to_open_meteo(error_code: str) -> bool:
    return error_code in {
        "provider_rate_limited",
        "provider_http_error",
        "provider_timeout",
        "provider_unavailable",
    }


def _fetch_provider_batch(
    checkpoints: list[dict[str, Any]],
    indices: list[int],
    cache_key_fn,
    fetch_fn,
    api_key: str,
) -> dict[str, tuple[dict[str, Any] | None, WeatherProviderError | None]]:
    unique_samples: dict[str, dict[str, Any]] = {}
    for index in indices:
        checkpoint = checkpoints[index]
        key = cache_key_fn(checkpoint)
        if key not in unique_samples:
            unique_samples[key] = checkpoint

    def _load(item: tuple[str, dict[str, Any]]):
        key, sample_checkpoint = item
        try:
            return key, fetch_fn(sample_checkpoint, api_key), None
        except WeatherProviderError as error:
            return key, None, error

    fetched: dict[str, tuple[dict[str, Any] | None, WeatherProviderError | None]] = {}
    items = list(unique_samples.items())
    if len(items) == 1:
        key, payload, error = _load(items[0])
        fetched[key] = (payload, error)
    elif items:
        with ThreadPoolExecutor(max_workers=min(MAX_FETCH_WORKERS, len(items))) as executor:
            for key, payload, error in executor.map(_load, items):
                fetched[key] = (payload, error)
    return fetched


def get_checkpoint_weather(
    checkpoints: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any] | None] = [None] * len(checkpoints)
    remaining_indices = list(range(len(checkpoints)))

    weatherapi_key = getattr(settings, "WEATHERAPI_KEY", "").strip()
    if weatherapi_key and remaining_indices:
        fetched = _fetch_provider_batch(
            checkpoints,
            remaining_indices,
            _weatherapi_cache_key,
            _fetch_weatherapi_forecast,
            weatherapi_key,
        )
        next_remaining: list[int] = []
        for index in remaining_indices:
            checkpoint = checkpoints[index]
            payload, error = fetched[_weatherapi_cache_key(checkpoint)]
            if error is not None:
                results[index] = {
                    **_unavailable_checkpoint(checkpoint, error.code),
                    "weather_source": WEATHERAPI_SOURCE,
                }
                next_remaining.append(index)
                continue
            item = _weather_for_checkpoint_weatherapi(checkpoint, payload)
            results[index] = item
            if item["weather_status"] != "available":
                next_remaining.append(index)
        remaining_indices = next_remaining

    openweather_key = getattr(settings, "OPENWEATHER_API_KEY", "").strip()
    if remaining_indices and openweather_key:
        fetched = _fetch_provider_batch(
            checkpoints,
            remaining_indices,
            _openweather_cache_key,
            _fetch_openweather_forecast,
            openweather_key,
        )
        next_remaining = []
        for index in remaining_indices:
            checkpoint = checkpoints[index]
            payload, error = fetched[_openweather_cache_key(checkpoint)]
            if error is not None:
                if results[index] is None:
                    results[index] = {
                        **_unavailable_checkpoint(checkpoint, error.code),
                        "weather_source": OPENWEATHER_SOURCE,
                    }
                next_remaining.append(index)
                continue
            item = _weather_for_checkpoint_openweather(checkpoint, payload)
            if item["weather_status"] == "available":
                results[index] = item
            else:
                if results[index] is None:
                    results[index] = item
                next_remaining.append(index)
        remaining_indices = next_remaining

    if remaining_indices:
        fallback_checkpoints = [checkpoints[i] for i in remaining_indices]
        try:
            forecasts = _fetch_forecasts(fallback_checkpoints)
            for index, checkpoint, forecast in zip(
                remaining_indices, fallback_checkpoints, forecasts
            ):
                item = _weather_for_checkpoint(checkpoint, forecast)
                if item["weather_status"] == "available" or results[index] is None:
                    results[index] = item
        except WeatherProviderError as error:
            for index, checkpoint in zip(remaining_indices, fallback_checkpoints):
                if results[index] is None:
                    results[index] = _unavailable_checkpoint(checkpoint, error.code)

    return [item for item in results if item is not None]
