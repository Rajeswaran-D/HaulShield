import { formatRouteLabel, formatWeatherSource } from "../format.js";

const CONDITION_LABELS = [
  ["Wind", "wind_mph", "wind_risk", "mph"],
  ["Rain", "rain_in_per_hour", "rain_risk", "in/hr"],
  ["Snow", "snow_in_per_hour", "snow_risk", "in/hr"],
];

function displayValue(value, unit, decimals = 1) {
  return value === null || value === undefined ? "Unavailable" : `${Number(value).toFixed(decimals)} ${unit}`;
}

function displayTime(value) {
  if (!value) {
    return "Unavailable";
  }
  const date = new Date(value);
  return Number.isFinite(date.getTime())
    ? date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" })
    : value;
}

function riskClass(value) {
  return `risk-text risk-text--${String(value || "unavailable").toLowerCase().replaceAll(" ", "-")}`;
}

export default function CheckpointDetails({ checkpoint, routeId }) {
  if (!checkpoint) {
    return (
      <section className="panel checkpoint-panel">
        <div className="panel-heading">
          <div>
            <p className="eyebrow">Map details</p>
            <h2>Checkpoint details</h2>
          </div>
        </div>
        <p className="muted-copy">Select a checkpoint marker to inspect its arrival forecast and risk.</p>
      </section>
    );
  }

  return (
    <section className="panel checkpoint-panel" aria-live="polite">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">{formatRouteLabel(routeId)}</p>
          <h2>Checkpoint {checkpoint.sequence_number}</h2>
        </div>
        <span className={riskClass(checkpoint.risk_level)}>{checkpoint.risk_level}</span>
      </div>

      <div className="checkpoint-meta">
        <div><span>Estimated arrival</span><strong>{displayTime(checkpoint.estimated_arrival_datetime)}</strong></div>
        <div><span>Forecast hour used</span><strong>{displayTime(checkpoint.forecast_timestamp)}</strong></div>
        <div><span>Route distance</span><strong>{Number(checkpoint.cumulative_distance_miles).toFixed(1)} mi ({(Number(checkpoint.cumulative_distance_miles) * 1.609344).toFixed(1)} km)</strong></div>
      </div>

      {checkpoint.weather_status === "unavailable" ? (
        <div className="weather-unavailable" role="status">
          <strong>Weather unavailable at arrival</strong>
          <span>
            {checkpoint.weather_error
              ? `Provider status: ${checkpoint.weather_error.replaceAll("_", " ")}.`
              : "No forecast values were returned for this checkpoint."}
          </span>
          <span>This checkpoint is not treated as low risk.</span>
        </div>
      ) : (
        <>
          <div className="condition-list">
            {CONDITION_LABELS.map(([label, valueKey, riskKey, unit]) => (
              <div className="condition-row" key={label}>
                <span>{label}</span>
                <strong>{displayValue(checkpoint[valueKey], unit, valueKey === "wind_mph" ? 1 : 3)}</strong>
                <span className={riskClass(checkpoint[riskKey])}>{checkpoint[riskKey]}</span>
              </div>
            ))}
          </div>
          <div className="checkpoint-overall">
            <span>Overall checkpoint risk</span>
            <strong className={riskClass(checkpoint.risk_level)}>{checkpoint.risk_level}</strong>
          </div>
        </>
      )}
      <p className="coordinate-copy">
        {Number(checkpoint.latitude).toFixed(4)}°,
        {" "}{Number(checkpoint.longitude).toFixed(4)}°
        {checkpoint.weather_source ? ` · Source: ${formatWeatherSource(checkpoint.weather_source)}` : ""}
      </p>
    </section>
  );
}

