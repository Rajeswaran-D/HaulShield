import assert from "node:assert/strict";
import test from "node:test";

import { formatRouteLabel, formatWeatherSource } from "../src/format.js";

test("formats provider route IDs without duplicating the word Route", () => {
  assert.equal(formatRouteLabel("route-1"), "Route 1");
  assert.equal(formatRouteLabel("route-2"), "Route 2");
  assert.equal(formatRouteLabel("Route 3"), "Route 3");
  assert.equal(formatRouteLabel("primary"), "Route primary");
  assert.equal(formatRouteLabel(""), "Route");
});

test("formats known weather source identifiers cleanly", () => {
  assert.equal(formatWeatherSource("weatherapi"), "WeatherAPI");
  assert.equal(formatWeatherSource("openweathermap"), "OpenWeatherMap");
  assert.equal(formatWeatherSource("open-meteo"), "Open-Meteo");
  assert.equal(formatWeatherSource("custom"), "custom");
  assert.equal(formatWeatherSource(null), "Unavailable");
});
