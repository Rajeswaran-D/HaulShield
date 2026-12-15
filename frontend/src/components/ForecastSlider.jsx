export default function ForecastSlider({
  hour,
  onChange,
  forecastStatus,
  availableCount,
  totalCount,
  forecastError,
}) {
  let statusText = "No route selected";
  if (forecastStatus === "loading") {
    statusText = "Loading actual forecast…";
  } else if (forecastStatus === "error") {
    statusText = forecastError || "Forecast could not be loaded.";
  } else if (forecastStatus === "unavailable") {
    statusText = "Forecast unavailable for this hour.";
  } else if (forecastStatus === "available") {
    statusText = `${availableCount} of ${totalCount} checkpoints have forecast data`;
  }

  return (
    <div className="forecast-control">
      <div className="forecast-heading">
        <div>
          <p className="eyebrow">Forecast visualization</p>
          <h3>{hour} hours after departure</h3>
        </div>
        <span className={`forecast-state forecast-state--${forecastStatus}`}>
          {forecastStatus === "loading" ? "Loading" : forecastStatus === "error" ? "Error" : forecastStatus === "unavailable" ? "Unavailable" : "Live API data"}
        </span>
      </div>
      <label className="sr-only" htmlFor="forecast-hour">Forecast hours after departure</label>
      <input
        id="forecast-hour"
        className="forecast-range"
        type="range"
        min="0"
        max="48"
        step="1"
        value={hour}
        onChange={(event) => onChange(Number(event.target.value))}
        aria-valuetext={`${hour} hours after departure`}
      />
      <div className="range-labels"><span>Departure · 0h</span><span>+48h</span></div>
      <p className={`forecast-status-copy ${forecastStatus === "error" || forecastStatus === "unavailable" ? "forecast-status-copy--warning" : ""}`} role="status">
        {statusText}
      </p>
      <p className="forecast-disclaimer">
        This map snapshot is separate from route risk, which uses each checkpoint’s estimated arrival forecast.
      </p>
    </div>
  );
}

