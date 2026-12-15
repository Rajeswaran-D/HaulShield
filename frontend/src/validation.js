export const CHECKPOINT_INTERVALS = [10, 25, 50];

export function validateTripForm(values) {
  const errors = {};

  if (!values.origin?.trim()) {
    errors.origin = "Enter an origin.";
  }
  if (!values.destination?.trim()) {
    errors.destination = "Enter a destination.";
  }
  if (!values.departureDateTime) {
    errors.departureDateTime = "Choose a departure date and time.";
  } else if (!Number.isFinite(new Date(values.departureDateTime).getTime())) {
    errors.departureDateTime = "Enter a valid departure date and time.";
  }

  const loadWeight = Number(values.loadWeightLb);
  if (values.loadWeightLb === "" || !Number.isFinite(loadWeight) || loadWeight < 0) {
    errors.loadWeightLb = "Enter a valid non-negative load weight.";
  }

  if (!CHECKPOINT_INTERVALS.includes(Number(values.intervalMiles))) {
    errors.intervalMiles = "Choose a 10, 25, or 50 mile interval.";
  }

  return errors;
}

export function localDateTimeToIso(value) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) {
    throw new Error("Enter a valid departure date and time.");
  }
  return date.toISOString();
}

