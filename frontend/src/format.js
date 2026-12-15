export function formatRouteLabel(routeId) {
  const raw = String(routeId ?? "").trim();
  if (!raw) {
    return "Route";
  }
  const match = raw.match(/^route[-_\s]*(\d+)$/i);
  if (match) {
    return `Route ${match[1]}`;
  }
  if (/^route\b/i.test(raw)) {
    return raw.replace(/^route/i, "Route");
  }
  return `Route ${raw}`;
}

const WEATHER_SOURCE_LABELS = {
  weatherapi: "WeatherAPI",
  openweathermap: "OpenWeatherMap",
  "open-meteo": "Open-Meteo",
};

export function formatWeatherSource(source) {
  if (!source) {
    return "Unavailable";
  }
  return WEATHER_SOURCE_LABELS[source] || source;
}
