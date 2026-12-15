import { useState } from "react";
import { CHECKPOINT_INTERVALS, localDateTimeToIso, validateTripForm } from "../validation.js";

const EMPTY_TRIP = {
  origin: "",
  destination: "",
  departureDateTime: "",
  loadWeightLb: "",
  intervalMiles: "25",
};

function FieldError({ children }) {
  return children ? <p className="field-error" role="alert">{children}</p> : null;
}

export default function TripForm({ isLoading, onSubmit }) {
  const [values, setValues] = useState(EMPTY_TRIP);
  const [errors, setErrors] = useState({});

  function updateField(event) {
    const { name, value } = event.target;
    setValues((current) => ({ ...current, [name]: value }));
    setErrors((current) => ({ ...current, [name]: undefined }));
  }

  function submitTrip(event) {
    event.preventDefault();
    const validationErrors = validateTripForm(values);
    setErrors(validationErrors);
    if (Object.keys(validationErrors).length > 0) {
      return;
    }

    onSubmit({
      origin: values.origin.trim(),
      destination: values.destination.trim(),
      departureDatetime: localDateTimeToIso(values.departureDateTime),
      loadWeightLb: Number(values.loadWeightLb),
      intervalMiles: Number(values.intervalMiles),
    });
  }

  return (
    <section className="panel trip-panel" aria-labelledby="trip-form-heading">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">Plan a trip</p>
          <h2 id="trip-form-heading">Trip details</h2>
        </div>
        <span className="step-badge">01</span>
      </div>
      <form className="trip-form" onSubmit={submitTrip} noValidate>
        <div className="field">
          <label htmlFor="origin">Origin</label>
          <input
            autoComplete="street-address"
            id="origin"
            name="origin"
            onChange={updateField}
            placeholder="City, address, or landmark"
            value={values.origin}
            aria-invalid={Boolean(errors.origin)}
            aria-describedby={errors.origin ? "origin-error" : undefined}
          />
          <FieldError>{errors.origin && <span id="origin-error">{errors.origin}</span>}</FieldError>
        </div>

        <div className="field">
          <label htmlFor="destination">Destination</label>
          <input
            id="destination"
            name="destination"
            onChange={updateField}
            placeholder="Where are you headed?"
            value={values.destination}
            aria-invalid={Boolean(errors.destination)}
            aria-describedby={errors.destination ? "destination-error" : undefined}
          />
          <FieldError>{errors.destination && <span id="destination-error">{errors.destination}</span>}</FieldError>
        </div>

        <div className="field">
          <label htmlFor="departureDateTime">Departure date and time</label>
          <input
            id="departureDateTime"
            name="departureDateTime"
            onChange={updateField}
            type="datetime-local"
            value={values.departureDateTime}
            aria-invalid={Boolean(errors.departureDateTime)}
            aria-describedby={errors.departureDateTime ? "departure-error" : undefined}
          />
          <FieldError>{errors.departureDateTime && <span id="departure-error">{errors.departureDateTime}</span>}</FieldError>
        </div>

        <div className="form-grid">
          <div className="field">
            <label htmlFor="loadWeightLb">Truck load <span>(lb)</span></label>
            <input
              id="loadWeightLb"
              inputMode="decimal"
              name="loadWeightLb"
              onChange={updateField}
              placeholder="e.g. 28000"
              type="number"
              min="0"
              step="any"
              value={values.loadWeightLb}
              aria-invalid={Boolean(errors.loadWeightLb)}
              aria-describedby={errors.loadWeightLb ? "weight-error" : undefined}
            />
            <FieldError>{errors.loadWeightLb && <span id="weight-error">{errors.loadWeightLb}</span>}</FieldError>
          </div>
          <div className="field">
            <label htmlFor="intervalMiles">Checkpoint spacing</label>
            <select
              id="intervalMiles"
              name="intervalMiles"
              onChange={updateField}
              value={values.intervalMiles}
              aria-invalid={Boolean(errors.intervalMiles)}
              aria-describedby={errors.intervalMiles ? "interval-error" : undefined}
            >
              {CHECKPOINT_INTERVALS.map((interval) => (
                <option key={interval} value={interval}>{interval} miles</option>
              ))}
            </select>
            <FieldError>{errors.intervalMiles && <span id="interval-error">{errors.intervalMiles}</span>}</FieldError>
          </div>
        </div>

        <button className="primary-button submit-button" disabled={isLoading} type="submit">
          {isLoading ? (
            <>
              <span className="spinner" aria-hidden="true" />
              Checking routes…
            </>
          ) : (
            <>
              <span aria-hidden="true">→</span>
              Generate route options
            </>
          )}
        </button>
        <p className="form-note">Weather and safety are assessed at estimated checkpoint arrival times.</p>
      </form>
    </section>
  );
}

