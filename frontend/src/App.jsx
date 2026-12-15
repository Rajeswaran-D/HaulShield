import { lazy, Suspense, useEffect, useRef, useState } from "react";
import {
  calculateRouteRisk,
  geocodeLocation,
  getAlternativeRoutes,
  getCheckpointWeather,
  getRouteCheckpoints,
  getRouteRecommendation,
} from "./api.js";
import CheckpointDetails from "./components/CheckpointDetails.jsx";
import ForecastSlider from "./components/ForecastSlider.jsx";
import RecommendationSummary from "./components/RecommendationSummary.jsx";
import RouteComparison from "./components/RouteComparison.jsx";
import TripForm from "./components/TripForm.jsx";
import { formatRouteLabel } from "./format.js";

const RoutingMap = lazy(() => import("./components/RoutingMap.jsx"));

function weatherAtOffset(checkpoints, departureDatetime, hour) {
  const forecastDate = new Date(
    new Date(departureDatetime).getTime() + hour * 60 * 60 * 1000,
  ).toISOString();
  return checkpoints.map((checkpoint) => ({
    checkpoint_id: checkpoint.checkpoint_id,
    sequence_number: checkpoint.sequence_number,
    latitude: checkpoint.latitude,
    longitude: checkpoint.longitude,
    estimated_arrival_datetime: forecastDate,
  }));
}

function routeCheckpointCount(routes, routeId) {
  return routes.find((item) => item.route.route_id === routeId)?.risk.checkpoints.length || 0;
}

function App() {
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");
  const [results, setResults] = useState(null);
  const [selectedRouteId, setSelectedRouteId] = useState(null);
  const [selectedCheckpointId, setSelectedCheckpointId] = useState(null);
  const [forecastHour, setForecastHour] = useState(0);
  const [forecastState, setForecastState] = useState({
    status: "idle",
    checkpoints: [],
    error: "",
  });
  const requestIdRef = useRef(0);
  const requestControllerRef = useRef(null);
  const forecastControllerRef = useRef(null);
  const forecastRequestIdRef = useRef(0);
  const forecastCacheRef = useRef(new Map());

  const routes = results?.routes || [];
  const activeRoute = routes.find((item) => item.route.route_id === selectedRouteId) || null;
  const selectedCheckpoint = activeRoute?.risk.checkpoints.find(
    (item) => item.checkpoint_id === selectedCheckpointId,
  ) || null;
  const recommendation = results?.recommendation;
  const recommendedRoute = recommendation?.route_comparison.find(
    (item) => item.route_id === recommendation.recommended_route_id,
  );
  const forecastAvailableCount = forecastState.checkpoints.filter(
    (item) => item.weather_status === "available",
  ).length;

  useEffect(() => () => {
    requestControllerRef.current?.abort();
    forecastControllerRef.current?.abort();
  }, []);

  async function generateTrip(trip) {
    requestControllerRef.current?.abort();
    const controller = new AbortController();
    requestControllerRef.current = controller;
    const requestId = ++requestIdRef.current;
    setIsLoading(true);
    setError("");
    setResults(null);
    setSelectedRouteId(null);
    setSelectedCheckpointId(null);
    setForecastState({ status: "idle", checkpoints: [], error: "" });

    try {
      const [origin, destination] = await Promise.all([
        geocodeLocation(trip.origin, controller.signal),
        geocodeLocation(trip.destination, controller.signal),
      ]);
      const alternatives = await getAlternativeRoutes(
        { latitude: origin.latitude, longitude: origin.longitude },
        { latitude: destination.latitude, longitude: destination.longitude },
        controller.signal,
        trip.loadWeightLb,
      );
      if (!alternatives.routes.length) {
        throw new Error("No route alternatives were returned for this trip.");
      }

      const routeResults = await Promise.all(alternatives.routes.map(async (route) => {
        const checkpointData = await getRouteCheckpoints(
          route,
          trip.departureDatetime,
          trip.intervalMiles,
          controller.signal,
        );
        if (checkpointData.checkpoints.length > 300) {
          throw new Error(
            `Route ${route.route_id} has more than 300 checkpoints. The current backend risk and weather endpoints accept up to 300 per route.`,
          );
        }
        const weatherData = await getCheckpointWeather(
          checkpointData.checkpoints,
          controller.signal,
        );
        const risk = await calculateRouteRisk(
          route,
          checkpointData.checkpoints,
          weatherData.checkpoints,
          trip.loadWeightLb,
          trip.intervalMiles,
          controller.signal,
        );
        return { route, checkpointData, risk };
      }));

      const recommendationData = await getRouteRecommendation(
        alternatives.routes,
        routeResults.map((item) => item.risk),
        controller.signal,
      );
      if (requestId !== requestIdRef.current) {
        return;
      }

      const tripResult = {
        trip,
        origin,
        destination,
        routes: routeResults,
        recommendation: recommendationData,
      };
      setResults(tripResult);
      setSelectedRouteId(
        recommendationData.recommended_route_id
        || routeResults[0]?.route.route_id
        || null,
      );
      setForecastHour(0);
    } catch (requestError) {
      if (requestError.name !== "AbortError" && requestId === requestIdRef.current) {
        setError(requestError.message || "The trip could not be analyzed.");
      }
    } finally {
      if (requestId === requestIdRef.current) {
        setIsLoading(false);
      }
    }
  }

  useEffect(() => {
    if (!activeRoute || !results?.trip) {
      setForecastState({ status: "idle", checkpoints: [], error: "" });
      return undefined;
    }

    const requestId = ++forecastRequestIdRef.current;
    const checkpointKey = activeRoute.risk.checkpoints
      .map((item) => `${item.checkpoint_id}:${item.latitude},${item.longitude}`)
      .join("|");
    const cacheKey = `${activeRoute.route.route_id}:${results.trip.departureDatetime}:${forecastHour}:${checkpointKey}`;
    const cached = forecastCacheRef.current.get(cacheKey);
    if (cached) {
      setForecastState({
        status: cached.availableCount ? "available" : "unavailable",
        checkpoints: cached.checkpoints,
        error: "",
      });
      return undefined;
    }

    forecastControllerRef.current?.abort();
    const controller = new AbortController();
    forecastControllerRef.current = controller;
    setForecastState({ status: "loading", checkpoints: [], error: "" });
    const timer = window.setTimeout(async () => {
      try {
        const checkpointInputs = weatherAtOffset(
          activeRoute.risk.checkpoints,
          results.trip.departureDatetime,
          forecastHour,
        );
        const forecast = await getCheckpointWeather(checkpointInputs, controller.signal);
        if (requestId !== forecastRequestIdRef.current) {
          return;
        }
        const availableCount = forecast.checkpoints.filter(
          (item) => item.weather_status === "available",
        ).length;
        forecastCacheRef.current.set(cacheKey, {
          checkpoints: forecast.checkpoints,
          availableCount,
        });
        setForecastState({
          status: availableCount ? "available" : "unavailable",
          checkpoints: forecast.checkpoints,
          error: "",
        });
      } catch (forecastError) {
        if (forecastError.name !== "AbortError" && requestId === forecastRequestIdRef.current) {
          setForecastState({
            status: "error",
            checkpoints: [],
            error: forecastError.message || "Forecast could not be loaded.",
          });
        }
      }
    }, 250);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [activeRoute, forecastHour, results]);

  function selectRoute(routeId) {
    setSelectedRouteId(routeId);
    setSelectedCheckpointId(null);
  }

  function selectCheckpoint(checkpointId) {
    setSelectedCheckpointId(checkpointId);
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="HaulShield home">
          <span className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 32 32" fill="none">
              <path d="M5 22.5h14.2l3.2-6.1H27l2 6.1v2.2h-2.7a3 3 0 0 1-5.8 0h-8a3 3 0 0 1-5.8 0H4v-3.1Z" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
              <path d="M7.5 13.2h9.8M10.2 9.4h9.2M21.5 7.5l-2.2 5.1h4.2l-3.3 5.2" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </span>
          <span className="brand-copy"><strong>HaulShield</strong><small>Route intelligence</small></span>
        </a>
        <div className="topbar-meta"><span className="live-dot" /> WEATHER-AWARE ROUTING <span className="topbar-divider">·</span> GLOBAL</div>
      </header>

      <main className="dashboard">
        <aside className="planning-column">
          <div className="intro-copy">
            <p className="eyebrow">Plan with the forecast in mind</p>
            <h1>Make the miles<br />work <em>smarter.</em></h1>
            <p>Compare real driving routes against checkpoint weather and load-aware road risk.</p>
          </div>
          <TripForm isLoading={isLoading} onSubmit={generateTrip} />
          {error && (
            <div className="error-banner" role="alert">
              <strong>We couldn’t complete that trip.</strong>
              <span>{error}</span>
            </div>
          )}
          {isLoading && (
            <div className="progress-card" role="status" aria-live="polite">
              <span className="spinner spinner--dark" aria-hidden="true" />
              <div><strong>Analyzing your trip</strong><span>Checking routes, checkpoints, and arrival-time weather.</span></div>
            </div>
          )}
          <div className="privacy-note">
            <span aria-hidden="true">⌁</span>
            <p>Trip details are used to calculate this route comparison and are not saved to an account.</p>
          </div>
        </aside>

        <section className="results-column" aria-label="Trip analysis results">
          {!results && !isLoading ? (
            <div className="empty-dashboard">
              <div className="empty-map-art" aria-hidden="true">
                <svg viewBox="0 0 460 180" fill="none">
                  <path d="M0 128c48-35 65-10 110-35 36-20 47-58 88-47s39 61 85 48c38-11 38-42 78-35 36 7 47 37 99 10" stroke="#d7e2df" strokeWidth="2" strokeDasharray="5 8" />
                  <path d="M0 91c54 22 86 15 130-12 41-25 55-32 89-11s46 51 84 44c46-8 43-59 83-62 28-2 48 19 74 9" stroke="#e0e8e4" strokeWidth="2" />
                  <path d="M42 138c37-11 66-29 91-50 30-25 48-36 74-25 26 11 31 39 61 41 31 2 47-24 64-43 18-21 32-30 52-24" stroke="#d89030" strokeWidth="3" strokeLinecap="round" strokeDasharray="1 9" />
                  <circle cx="42" cy="138" r="6" fill="#d89030" stroke="white" strokeWidth="3" />
                  <circle cx="384" cy="37" r="6" fill="#1e8979" stroke="white" strokeWidth="3" />
                  <path d="M208 52c-9 0-16 7-16 16 0 12 16 28 16 28s16-16 16-28c0-9-7-16-16-16Z" fill="#fff" stroke="#1b3440" strokeWidth="2" />
                  <circle cx="208" cy="68" r="5" fill="#d89030" />
                </svg>
              </div>
              <span className="empty-kicker">Your next trip, clearer</span>
              <h2>Routes with the forecast<br />built in.</h2>
              <p>Enter a trip to see real route alternatives, checkpoint weather, and a safety-first comparison.</p>
              <div className="empty-feature-row">
                <span><i className="feature-dot feature-dot--route" /> Real route options</span>
                <span><i className="feature-dot feature-dot--weather" /> Arrival-time weather</span>
                <span><i className="feature-dot feature-dot--risk" /> Load-aware risk</span>
              </div>
            </div>
          ) : (
            <>
              {results && (
                <>
                  <div className="results-heading">
                    <div>
                      <p className="eyebrow">Trip analysis</p>
                      <h2>{results.origin.display_name} <span>to</span> {results.destination.display_name}</h2>
                    </div>
                    <span className="route-count">{routes.length} real alternative{routes.length === 1 ? "" : "s"}</span>
                  </div>
                  <RecommendationSummary recommendation={recommendation} route={recommendedRoute} />
                  <RouteComparison
                    comparison={recommendation.route_comparison}
                    selectedRouteId={selectedRouteId}
                    recommendedRouteId={recommendation.recommended_route_id}
                    onSelectRoute={selectRoute}
                  />
                  <section className="panel map-panel" aria-labelledby="map-heading">
                    <div className="map-panel-heading">
                      <div>
                        <p className="eyebrow">Route corridor</p>
                        <h2 id="map-heading">Weather &amp; checkpoints</h2>
                      </div>
                      <span className="map-focus-label">
                        {recommendation.recommended_route_id
                          ? selectedRouteId === recommendation.recommended_route_id
                            ? "Recommended route"
                            : "Selected alternative"
                          : "Map focus · not a recommendation"}
                      </span>
                    </div>
                    <ForecastSlider
                      hour={forecastHour}
                      onChange={setForecastHour}
                      forecastStatus={forecastState.status}
                      availableCount={forecastAvailableCount}
                      totalCount={routeCheckpointCount(routes, selectedRouteId)}
                      forecastError={forecastState.error}
                    />
                    <div className="map-legend" aria-label="Map legend">
                      <div className="legend-routes">
                        {routes.map(({ route }, index) => (
                          <span key={route.route_id}>
                            <i style={{ backgroundColor: ["#d78b28", "#3f75b8", "#168477"][index % 3] }} />
                            Route {index + 1}
                          </span>
                        ))}
                      </div>
                      <div className="legend-risks">
                        {["Low", "Moderate", "High", "Severe", "No Travel", "Unavailable"].map((level) => (
                          <span key={level}><i className={`legend-risk-dot legend-risk-dot--${level.toLowerCase().replaceAll(" ", "-")}`} />{level}</span>
                        ))}
                      </div>
                      <div className="heat-legend"><span>Precipitation heat · rain + snow</span><i /><small>0 → 0.5+ in/hr</small></div>
                    </div>
                    <Suspense fallback={<div className="map-loading" role="status">Loading interactive map…</div>}>
                      <RoutingMap
                        routes={routes}
                        activeRoute={activeRoute}
                        selectedRouteId={selectedRouteId}
                        selectedCheckpointId={selectedCheckpointId}
                        forecastWeather={forecastState.checkpoints}
                        onSelectRoute={selectRoute}
                        onSelectCheckpoint={selectCheckpoint}
                      />
                    </Suspense>
                    <p className="map-caption">
                      Heat layer uses actual forecast precipitation at checkpoints for the selected hour. Base map © OpenStreetMap contributors.
                    </p>
                    <div className="checkpoint-picker" aria-label="Select a route checkpoint">
                      <p className="eyebrow">{formatRouteLabel(selectedRouteId)} checkpoints</p>
                      <div className="checkpoint-picker-list">
                        {activeRoute?.risk.checkpoints.map((checkpoint) => (
                          <button
                            aria-pressed={checkpoint.checkpoint_id === selectedCheckpointId}
                            className={`checkpoint-chip ${checkpoint.checkpoint_id === selectedCheckpointId ? "checkpoint-chip--selected" : ""}`}
                            key={checkpoint.checkpoint_id}
                            onClick={() => selectCheckpoint(checkpoint.checkpoint_id)}
                            title={`Checkpoint ${checkpoint.sequence_number}: ${checkpoint.risk_level}`}
                            type="button"
                          >
                            <i className={`legend-risk-dot legend-risk-dot--${checkpoint.risk_level.toLowerCase().replaceAll(" ", "-")}`} />
                            CP {checkpoint.sequence_number}
                          </button>
                        ))}
                      </div>
                    </div>
                    <CheckpointDetails checkpoint={selectedCheckpoint} routeId={selectedRouteId} />
                  </section>
                </>
              )}
            </>
          )}
        </section>
      </main>
      <footer className="app-footer">
        <span>HaulShield <b>·</b> Weather-aware truck routing</span>
        <span>Forecasts inform planning; always follow posted road guidance and current conditions.</span>
      </footer>
    </div>
  );
}

export default App;
