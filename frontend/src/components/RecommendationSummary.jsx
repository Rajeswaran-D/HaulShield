import { formatRouteLabel } from "../format.js";

function formatDuration(minutes) {
  const totalMinutes = Math.round(minutes);
  const hours = Math.floor(totalMinutes / 60);
  const remainingMinutes = totalMinutes % 60;
  return hours ? `${hours}h ${remainingMinutes}m` : `${remainingMinutes} min`;
}

function formatMiles(value) {
  const miles = Number(value);
  return `${miles.toFixed(1)} mi (${(miles * 1.609344).toFixed(1)} km)`;
}

export default function RecommendationSummary({ recommendation, route }) {
  if (!recommendation) {
    return null;
  }

  const isRecommended = Boolean(recommendation.recommended_route_id);
  const title = isRecommended
    ? formatRouteLabel(recommendation.recommended_route_id)
    : "No definitive safe route";

  return (
    <section
      className={`recommendation-card ${isRecommended ? "recommendation-card--safe" : "recommendation-card--caution"}`}
      aria-labelledby="recommendation-title"
    >
      <div className="recommendation-symbol" aria-hidden="true">
        {isRecommended ? "✓" : "!"}
      </div>
      <div className="recommendation-content">
        <p className="eyebrow">{isRecommended ? "Safest eligible option" : "Safety status"}</p>
        <div className="recommendation-title-row">
          <h2 id="recommendation-title">{title}</h2>
          <span className={`status-pill status-pill--${isRecommended ? "safe" : "caution"}`}>
            {recommendation.recommendation_status.replaceAll("_", " ")}
          </span>
        </div>
        <p className="recommendation-reason">{recommendation.recommendation_reason}</p>
        {route && (
          <div className="recommendation-metrics" aria-label="Recommended route metrics">
            <div><strong>{formatMiles(route.distance_miles)}</strong><span>Distance</span></div>
            <div><strong>{formatDuration(route.duration_seconds / 60)}</strong><span>Drive time</span></div>
            <div><strong>{Number(route.severe_miles).toFixed(1)} mi</strong><span>Severe</span></div>
            <div><strong>{Number(route.high_miles).toFixed(1)} mi</strong><span>High</span></div>
            <div><strong>{Number(route.no_travel_miles).toFixed(1)} mi</strong><span>No Travel</span></div>
          </div>
        )}
      </div>
    </section>
  );
}

