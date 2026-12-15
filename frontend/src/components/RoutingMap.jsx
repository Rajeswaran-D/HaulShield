import { useEffect, useRef, useState } from "react";
import {
  AttributionControl,
  LngLatBounds,
  Map as MapLibreMap,
  NavigationControl,
  setWorkerUrl,
} from "maplibre-gl";
import mapWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";

const EMPTY_FEATURES = { type: "FeatureCollection", features: [] };
setWorkerUrl(mapWorkerUrl);
const RISK_COLORS = {
  Low: "#16866f",
  Moderate: "#c59b24",
  High: "#df8526",
  Severe: "#d95738",
  "No Travel": "#b42335",
  unavailable: "#8a98a6",
};

function routeFeatures(routes) {
  const colors = ["#d78b28", "#3f75b8", "#168477"];
  return {
    type: "FeatureCollection",
    features: routes
      .filter((item) => item.route.geometry?.type === "LineString")
      .map((item, index) => ({
        type: "Feature",
        properties: { routeId: item.route.route_id, color: colors[index % colors.length] },
        geometry: item.route.geometry,
      })),
  };
}

function checkpointFeatures(route, selectedCheckpointId) {
  if (!route) {
    return EMPTY_FEATURES;
  }
  return {
    type: "FeatureCollection",
    features: route.risk.checkpoints.map((checkpoint) => ({
      type: "Feature",
      properties: {
        checkpointId: checkpoint.checkpoint_id,
        risk: checkpoint.risk_level,
        selected: checkpoint.checkpoint_id === selectedCheckpointId,
        sequence: checkpoint.sequence_number,
      },
      geometry: {
        type: "Point",
        coordinates: [checkpoint.longitude, checkpoint.latitude],
      },
    })),
  };
}

function weatherFeatures(weather) {
  return {
    type: "FeatureCollection",
    features: (weather || [])
      .filter((checkpoint) => (
        checkpoint.weather_status === "available"
        && Number.isFinite(checkpoint.latitude)
        && Number.isFinite(checkpoint.longitude)
      ))
      .map((checkpoint) => {
        const precipitation = checkpoint.rain_in_per_hour + checkpoint.snow_in_per_hour;
        return {
          type: "Feature",
          properties: { intensity: Math.min(1, precipitation / 0.5) },
          geometry: {
            type: "Point",
            coordinates: [checkpoint.longitude, checkpoint.latitude],
          },
        };
      }),
  };
}

function routeBounds(routes) {
  const points = [];
  routes.forEach(({ route }) => {
    const coordinates = route.geometry?.coordinates;
    if (!Array.isArray(coordinates)) {
      return;
    }
    coordinates.forEach((position) => {
      if (
        Array.isArray(position)
        && Number.isFinite(position[0])
        && Number.isFinite(position[1])
      ) {
        points.push([position[0], position[1]]);
      }
    });
  });
  return points;
}

export default function RoutingMap({
  routes,
  activeRoute,
  selectedRouteId,
  selectedCheckpointId,
  forecastWeather,
  onSelectRoute,
  onSelectCheckpoint,
}) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const callbacksRef = useRef({ onSelectRoute, onSelectCheckpoint });
  const fittedRef = useRef(false);
  const [mapReady, setMapReady] = useState(false);
  const [mapError, setMapError] = useState("");

  callbacksRef.current = { onSelectRoute, onSelectCheckpoint };

  useEffect(() => {
    if (!containerRef.current) {
      return undefined;
    }

    let map;
    try {
      map = new MapLibreMap({
        container: containerRef.current,
        center: [-98.5, 39.5],
        zoom: 3.2,
        attributionControl: false,
        style: {
          version: 8,
          sources: {
            osm: {
              type: "raster",
              tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
              tileSize: 256,
              attribution: "© OpenStreetMap contributors",
            },
          },
          layers: [{ id: "osm-tiles", type: "raster", source: "osm" }],
        },
      });
    } catch {
      setMapError("The interactive map could not be initialized in this browser.");
      return undefined;
    }
    mapRef.current = map;
    map.addControl(new NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new AttributionControl({ compact: true }), "bottom-right");
    map.on("error", (event) => {
      if (mapRef.current === map && event.error) {
        const source = event.sourceId ? ` (${event.sourceId})` : "";
        const message = event.error.message
          ? `Map rendering issue${source}: ${event.error.message}`
          : `A map layer or tile${source} could not be rendered.`;
        setMapError((current) => (
          current.includes(message) ? current : [current, message].filter(Boolean).join(" ")
        ));
      }
    });

    map.on("load", () => {
      if (mapRef.current !== map) {
        return;
      }
      map.addSource("route-data", { type: "geojson", data: EMPTY_FEATURES });
      map.addSource("forecast-data", { type: "geojson", data: EMPTY_FEATURES });
      map.addLayer({
        id: "weather-heatmap",
        type: "heatmap",
        source: "forecast-data",
        maxzoom: 14,
        paint: {
          "heatmap-weight": ["get", "intensity"],
          "heatmap-intensity": 0.9,
          "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 3, 16, 10, 34],
          "heatmap-opacity": 0.72,
          "heatmap-color": [
            "interpolate",
            ["linear"],
            ["heatmap-density"],
            0,
            "rgba(251,191,36,0)",
            0.25,
            "rgba(251,191,36,0.28)",
            0.55,
            "rgba(239,126,58,0.58)",
            1,
            "rgba(190,44,55,0.78)",
          ],
        },
      });
      map.addSource("checkpoint-data", { type: "geojson", data: EMPTY_FEATURES });
      map.addLayer({
        id: "route-lines",
        type: "line",
        source: "route-data",
        layout: { "line-cap": "round", "line-join": "round" },
        paint: {
          "line-color": ["get", "color"],
          "line-width": [
            "case",
            ["==", ["get", "routeId"], selectedRouteId || ""],
            6,
            3,
          ],
          "line-opacity": [
            "case",
            ["==", ["get", "routeId"], selectedRouteId || ""],
            0.98,
            0.64,
          ],
        },
      });
      map.addLayer({
        id: "checkpoint-markers",
        type: "circle",
        source: "checkpoint-data",
        paint: {
          "circle-radius": [
            "case",
            ["boolean", ["get", "selected"], false],
            9,
            6,
          ],
          "circle-color": [
            "match",
            ["get", "risk"],
            "Low", RISK_COLORS.Low,
            "Moderate", RISK_COLORS.Moderate,
            "High", RISK_COLORS.High,
            "Severe", RISK_COLORS.Severe,
            "No Travel", RISK_COLORS["No Travel"],
            RISK_COLORS.unavailable,
          ],
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 2,
        },
      });

      map.on("click", "route-lines", (event) => {
        const routeId = event.features?.[0]?.properties?.routeId;
        if (routeId) {
          callbacksRef.current.onSelectRoute(routeId);
        }
      });
      map.on("click", "checkpoint-markers", (event) => {
        const checkpointId = event.features?.[0]?.properties?.checkpointId;
        if (checkpointId) {
          callbacksRef.current.onSelectCheckpoint(checkpointId);
        }
      });
      map.on("mouseenter", "route-lines", () => { map.getCanvas().style.cursor = "pointer"; });
      map.on("mouseleave", "route-lines", () => { map.getCanvas().style.cursor = ""; });
      map.on("mouseenter", "checkpoint-markers", () => { map.getCanvas().style.cursor = "pointer"; });
      map.on("mouseleave", "checkpoint-markers", () => { map.getCanvas().style.cursor = ""; });
      setMapReady(true);
    });

    const resizeObserver = new ResizeObserver(() => map.resize());
    resizeObserver.observe(containerRef.current);
    return () => {
      resizeObserver.disconnect();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!mapReady || !map) {
      return;
    }
    map.getSource("route-data")?.setData(routeFeatures(routes));
    map.getSource("checkpoint-data")?.setData(
      checkpointFeatures(activeRoute, selectedCheckpointId),
    );
    map.getSource("forecast-data")?.setData(weatherFeatures(forecastWeather));
    map.setPaintProperty("route-lines", "line-width", [
      "case",
      ["==", ["get", "routeId"], selectedRouteId || ""],
      6,
      3,
    ]);
    map.setPaintProperty("route-lines", "line-opacity", [
      "case",
      ["==", ["get", "routeId"], selectedRouteId || ""],
      0.98,
      0.64,
    ]);

    const points = routeBounds(routes);
    if (points.length > 0 && fittedRef.current !== routes) {
      const bounds = points.reduce(
        (current, point) => current.extend(point),
        new LngLatBounds(points[0], points[0]),
      );
      map.fitBounds(bounds, { padding: 64, maxZoom: 11, duration: 700 });
      fittedRef.current = routes;
    }
  }, [activeRoute, forecastWeather, mapReady, routes, selectedCheckpointId, selectedRouteId]);

  return (
    <div className="map-frame">
      <div
        className="route-map"
        ref={containerRef}
        role="application"
        aria-label="Interactive map showing route alternatives and checkpoint weather"
      />
      {mapError && <div className="map-message map-message--error" role="alert">{mapError}</div>}
      {!mapError && routes.length === 0 && (
        <div className="map-message">Map appears after route alternatives are generated.</div>
      )}
    </div>
  );
}

