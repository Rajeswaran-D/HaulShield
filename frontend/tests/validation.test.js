import assert from "node:assert/strict";
import test from "node:test";
import { localDateTimeToIso, validateTripForm } from "../src/validation.js";

test("validates required trip fields and whitespace-only locations", () => {
  const errors = validateTripForm({
    origin: "   ",
    destination: "",
    departureDateTime: "",
    loadWeightLb: "",
    intervalMiles: "25",
  });

  assert.deepEqual(Object.keys(errors).sort(), [
    "departureDateTime",
    "destination",
    "loadWeightLb",
    "origin",
  ]);
});

test("rejects malformed departure times, negative loads, and unsupported intervals", () => {
  const errors = validateTripForm({
    origin: "Denver",
    destination: "Cheyenne",
    departureDateTime: "not-a-date",
    loadWeightLb: "-1",
    intervalMiles: "15",
  });

  assert.equal(errors.departureDateTime, "Enter a valid departure date and time.");
  assert.equal(errors.loadWeightLb, "Enter a valid non-negative load weight.");
  assert.equal(errors.intervalMiles, "Choose a 10, 25, or 50 mile interval.");
});

test("accepts a complete trip with a supported sampling interval", () => {
  assert.deepEqual(validateTripForm({
    origin: "Denver, CO",
    destination: "Cheyenne, WY",
    departureDateTime: "2026-12-15T08:30",
    loadWeightLb: "30000",
    intervalMiles: "10",
  }), {});
});

test("converts local datetime input into an ISO timestamp with timezone information", () => {
  const value = "2026-12-15T08:30";
  assert.equal(localDateTimeToIso(value), new Date(value).toISOString());
  assert.match(localDateTimeToIso(value), /Z$/);
});

