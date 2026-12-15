import { formatRouteLabel } from "../format.js";

const ROUTE_COLORS = ["#d78b28", "#3f75b8", "#168477"];

function displayDuration(seconds) {
  const minutes = Math.round(seconds / 60);
  const hours = Math.floor(minutes / 60);
  const remaining = minutes % 60;
  return hours ? `${hours}h ${remaining}m` : `${remaining} min`;
}

function displayScore(score) {
  return score === null || score === undefined ? "Unavailable" : Number(score).toFixed(2);
}

function eligibilityLabel(route) {
  if (route.rank !== null) {
    return `Eligible · rank ${route.rank}`;
  }
  if (route.eligibility_status === "ineligible_no_travel") {
    return "No Travel miles";
  }
  if (route.eligibility_status === "ineligible_incomplete_weather") {
    return "Incomplete weather";
  }
  return "No Travel + incomplete";
}

export default function RouteComparison({
  comparison,
  selectedRouteId,
  recommendedRouteId,
  onSelectRoute,
}) {
  return (
    <section className="panel comparison-panel" aria-labelledby="comparison-heading">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">Side-by-side</p>
          <h2 id="comparison-heading">Route comparison</h2>
        </div>
        <span className="count-badge">{comparison.length} options</span>
      </div>
      <div className="route-list">
        {comparison.map((route, index) => {
          const selected = route.route_id === selectedRouteId;
          const recommended = route.route_id === recommendedRouteId;
          const color = ROUTE_COLORS[index % ROUTE_COLORS.length];
          return (
            <button
              aria-pressed={selected}
              className={`route-card ${selected ? "route-card--selected" : ""}`}
              key={route.route_id}
              onClick={() => onSelectRoute(route.route_id)}
              style={{ "--route-color": color }}
              type="button"
            >
              <div className="route-card-top">
                <div className="route-name-group">
                  <span className="route-color-swatch" aria-hidden="true" />
                  <div>
                    <span className="route-kicker">Alternative {index + 1}</span>
                    <h3>{formatRouteLabel(route.route_id)}</h3>
                  </div>
                </div>
                <span className={`route-status ${recommended ? "route-status--recommended" : route.rank === null ? "route-status--ineligible" : ""}`}>
                  {recommended ? "Recommended" : eligibilityLabel(route)}
                </span>
              </div>
              <p className="route-summary-text">
                {route.route_summary?.duration
                  ? `Provider summary · ${displayDuration(route.route_summary.duration)}`
                  : "TomTom route alternative"}
              </p>
              <div className="route-stats">
                <div><strong>{Number(route.distance_miles).toFixed(1)} mi ({(Number(route.distance_miles) * 1.609344).toFixed(1)} km)</strong><span>distance</span></div>
                <div><strong>{displayDuration(route.duration_seconds)}</strong><span>drive time</span></div>
                <div><strong>{Number(route.severe_miles).toFixed(1)}</strong><span>severe mi</span></div>
                <div><strong>{Number(route.high_miles).toFixed(1)}</strong><span>high mi</span></div>
                <div><strong>{Number(route.no_travel_miles).toFixed(1)}</strong><span>no travel</span></div>
                <div><strong>{Number(route.unavailable_miles).toFixed(1)}</strong><span>weather unavailable</span></div>
              </div>
              <div className="route-card-bottom">
                <span>Average risk score <b>{displayScore(route.average_risk_score)}</b></span>
                {route.rank === null && (
                  <span className="eligibility-explanation">{route.eligibility_explanation}</span>
                )}
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}

