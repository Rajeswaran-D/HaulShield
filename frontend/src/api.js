const API_ROOT = (import.meta.env?.VITE_API_BASE_URL || "/api").replace(/\/+$/, "");

async function postJson(path, body, signal) {
  let response;
  try {
    response = await fetch(`${API_ROOT}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error.name === "AbortError") {
      throw error;
    }
    throw new Error("Could not reach the routing service. Check that Django is running.");
  }

  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("The routing service returned an unreadable response.");
  }

  if (!response.ok || payload.error) {
    const message = payload.error?.message || `Request failed (${response.status}).`;
    const details = flattenDetails(payload.error?.details);
    throw new Error(details ? `${message} ${details}` : message);
  }
  if (!payload.data) {
    throw new Error("The routing service returned an unexpected response.");
  }
  return payload.data;
}

function flattenDetails(details) {
  if (!details) {
    return "";
  }
  if (typeof details === "string") {
    return details;
  }
  if (Array.isArray(details)) {
    return details.map(flattenDetails).filter(Boolean).join(" ");
  }
  if (typeof details === "object") {
    return Object.values(details).map(flattenDetails).filter(Boolean).join(" ");
  }
  return "";
}

export function geocodeLocation(location, signal) {
  return postJson("/routes/geocode/", { location }, signal);
}

export function getAlternativeRoutes(origin, destination, signal, loadWeightLb) {
  const body = { origin, destination };
  if (Number.isFinite(loadWeightLb) && loadWeightLb > 0) {
    body.load_weight_lb = loadWeightLb;
  }
  return postJson("/routes/alternatives/", body, signal);
}

export function getRouteCheckpoints(route, departureDatetime, intervalMiles, signal) {
  return postJson(
    "/routes/checkpoints/",
    {
      geometry: route.geometry,
      distance_meters: route.distance_meters,
      duration_seconds: route.duration_seconds,
      departure_datetime: departureDatetime,
      checkpoint_interval_miles: intervalMiles,
    },
    signal,
  );
}

export function getCheckpointWeather(checkpoints, signal) {
  return postJson("/weather/checkpoints/", { checkpoints }, signal);
}

export function calculateRouteRisk(
  route,
  checkpoints,
  weather,
  loadWeightLb,
  intervalMiles,
  signal,
) {
  return postJson(
    "/risk/calculate/",
    {
      route: {
        route_id: route.route_id,
        distance_miles: route.distance_miles,
      },
      checkpoints,
      weather: { checkpoints: weather },
      load_weight_lb: loadWeightLb,
      sampling_interval_miles: intervalMiles,
    },
    signal,
  );
}

export function getRouteRecommendation(routes, riskResults, signal) {
  return postJson(
    "/routes/recommend/",
    {
      routes: routes.map((route) => ({
        route_id: route.route_id,
        distance_miles: route.distance_miles,
        duration_seconds: route.duration_seconds,
        summary: route.summary,
      })),
      risk_summaries: riskResults.map((result) => ({
        route_id: result.route_id,
        risk_summary: result.risk_summary,
      })),
    },
    signal,
  );
}

