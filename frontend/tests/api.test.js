import assert from "node:assert/strict";
import test, { afterEach } from "node:test";
import {
  calculateRouteRisk,
  geocodeLocation,
  getAlternativeRoutes,
  getCheckpointWeather,
  getRouteCheckpoints,
  getRouteRecommendation,
} from "../src/api.js";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

test("uses backend endpoint contracts and unwraps each data response", async () => {
  const calls = [];
  const responseBodies = [
    { latitude: 39.7, longitude: -104.9, display_name: "Denver" },
    { latitude: 41.1, longitude: -104.8, display_name: "Cheyenne" },
    { routes: [{ route_id: "r1" }] },
    { geometry: { type: "LineString", coordinates: [[-104.9, 39.7], [-104.8, 41.1]] }, checkpoints: [] },
    { checkpoints: [{ checkpoint_id: "checkpoint-1", weather_status: "unavailable" }] },
    { route_id: "r1", risk_summary: { severe_miles: 0 } },
    { recommended_route_id: "r1", route_comparison: [] },
  ];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options, body: JSON.parse(options.body) });
    const data = responseBodies[calls.length - 1];
    return { ok: true, status: 200, json: async () => ({ data }) };
  };

  const origin = await geocodeLocation("Denver");
  const destination = await geocodeLocation("Cheyenne");
  const route = {
    route_id: "r1",
    geometry: { type: "LineString", coordinates: [[-104.9, 39.7], [-104.8, 41.1]] },
    distance_meters: 1000,
    distance_miles: 0.62,
    duration_seconds: 900,
    summary: { distance: 1000, duration: 900 },
  };
  const alternatives = await getAlternativeRoutes(
    { latitude: origin.latitude, longitude: origin.longitude },
    { latitude: destination.latitude, longitude: destination.longitude },
  );
  const checkpointData = await getRouteCheckpoints(route, "2026-12-15T15:00:00Z", 10);
  const weather = await getCheckpointWeather([]);
  const risk = await calculateRouteRisk(route, [], weather.checkpoints, 30000, 10);
  const recommendation = await getRouteRecommendation([route], [risk]);

  assert.deepEqual(calls.map((call) => call.url), [
    "/api/routes/geocode/",
    "/api/routes/geocode/",
    "/api/routes/alternatives/",
    "/api/routes/checkpoints/",
    "/api/weather/checkpoints/",
    "/api/risk/calculate/",
    "/api/routes/recommend/",
  ]);
  assert.deepEqual(calls[2].body.origin, { latitude: 39.7, longitude: -104.9 });
  assert.equal(calls[3].body.checkpoint_interval_miles, 10);
  assert.deepEqual(calls[4].body, { checkpoints: [] });
  assert.equal(calls[5].body.route.route_id, "r1");
  assert.equal(calls[5].body.load_weight_lb, 30000);
  assert.equal(calls[6].body.risk_summaries[0].route_id, "r1");
  assert.equal(alternatives.routes[0].route_id, "r1");
  assert.equal(checkpointData.checkpoints.length, 0);
  assert.equal(recommendation.recommended_route_id, "r1");
});

test("surfaces backend errors and validation details without hiding them", async () => {
  globalThis.fetch = async () => ({
    ok: false,
    status: 400,
    json: async () => ({
      error: {
        message: "Request validation failed.",
        details: { location: ["This field is required."] },
      },
    }),
  });

  await assert.rejects(
    geocodeLocation(""),
    /Request validation failed\. This field is required\./,
  );
});

test("preserves abort errors and reports unavailable backend connectivity", async () => {
  globalThis.fetch = async () => {
    const error = new Error("cancelled");
    error.name = "AbortError";
    throw error;
  };
  await assert.rejects(geocodeLocation("Denver"), { name: "AbortError" });

  globalThis.fetch = async () => {
    throw new TypeError("network down");
  };
  await assert.rejects(geocodeLocation("Denver"), /Could not reach the routing service/);
});


test("forwards positive load_weight_lb to alternatives endpoint when provided", async () => {
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, body: JSON.parse(options.body) });
    return { ok: true, status: 200, json: async () => ({ data: { routes: [] } }) };
  };

  await getAlternativeRoutes({ latitude: 41.8, longitude: -87.6 }, { latitude: 39.7, longitude: -86.1 }, undefined, 42000);
  await getAlternativeRoutes({ latitude: 41.8, longitude: -87.6 }, { latitude: 39.7, longitude: -86.1 }, undefined, 0);

  assert.equal(calls[0].body.load_weight_lb, 42000);
  assert.equal("load_weight_lb" in calls[1].body, false);
});
