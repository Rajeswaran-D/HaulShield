import math
from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone
from geographiclib.geodesic import Geodesic

from routing.units import METERS_PER_MILE


DISTANCE_TOLERANCE_METERS = 100
DISTANCE_TOLERANCE_RATIO = 0.05
CHECKPOINT_TOLERANCE_METERS = 0.01


class CheckpointCalculationError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


def _validated_coordinates(
    geometry: Any,
) -> list[tuple[float, float]]:
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        raise CheckpointCalculationError(
            "geometry", "Geometry must be a GeoJSON LineString."
        )

    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list) or len(coordinates) < 2:
        raise CheckpointCalculationError(
            "geometry.coordinates",
            "LineString must contain at least two coordinate positions.",
        )

    points = []
    for index, position in enumerate(coordinates):
        if not isinstance(position, list) or len(position) not in (2, 3):
            raise CheckpointCalculationError(
                "geometry.coordinates",
                f"Coordinate at index {index} must contain longitude and latitude.",
            )
        if any(
            isinstance(value, bool) or not isinstance(value, (int, float))
            for value in position
        ):
            raise CheckpointCalculationError(
                "geometry.coordinates",
                f"Coordinate at index {index} has invalid longitude or latitude.",
            )
        try:
            position_values = [float(value) for value in position]
        except OverflowError as exc:
            raise CheckpointCalculationError(
                "geometry.coordinates",
                f"Coordinate at index {index} has invalid longitude or latitude.",
            ) from exc

        longitude, latitude = position_values[:2]
        if (
            any(not math.isfinite(value) for value in position_values)
            or not -180 <= longitude <= 180
            or not -90 <= latitude <= 90
        ):
            raise CheckpointCalculationError(
                "geometry.coordinates",
                f"Coordinate at index {index} has invalid longitude or latitude.",
            )
        points.append((longitude, latitude))
    return points


def _build_segments(
    points: list[tuple[float, float]],
) -> tuple[list[tuple[float, float, Any]], float]:
    segments = []
    cumulative_distance = 0.0
    for start, end in zip(points, points[1:]):
        start_longitude, start_latitude = start
        end_longitude, end_latitude = end
        inverse = Geodesic.WGS84.Inverse(
            start_latitude,
            start_longitude,
            end_latitude,
            end_longitude,
        )
        segment_distance = inverse["s12"]
        if segment_distance <= 0:
            continue
        line = Geodesic.WGS84.Line(
            start_latitude,
            start_longitude,
            inverse["azi1"],
        )
        segment_end_distance = cumulative_distance + segment_distance
        segments.append((cumulative_distance, segment_end_distance, line))
        cumulative_distance = segment_end_distance

    if cumulative_distance <= 0:
        raise CheckpointCalculationError(
            "geometry.coordinates", "LineString must have a non-zero length."
        )
    return segments, cumulative_distance


def _position_at_distance(
    segments: list[tuple[float, float, Any]],
    distance_meters: float,
) -> tuple[float, float]:
    for segment_start, segment_end, line in segments:
        if distance_meters <= segment_end:
            position = line.Position(max(0.0, distance_meters - segment_start))
            return position["lon2"], position["lat2"]
    raise CheckpointCalculationError(
        "geometry.coordinates", "Could not locate a checkpoint on the route."
    )


def generate_checkpoints(
    geometry: dict[str, Any],
    distance_meters: float,
    duration_seconds: float,
    departure_datetime: datetime,
    checkpoint_interval_miles: float,
) -> list[dict[str, Any]]:
    points = _validated_coordinates(geometry)
    segments, geometry_distance_meters = _build_segments(points)

    if not math.isfinite(distance_meters) or distance_meters <= 0:
        raise CheckpointCalculationError(
            "distance_meters", "Route distance must be greater than zero."
        )
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise CheckpointCalculationError(
            "duration_seconds", "Route duration must be greater than zero."
        )
    if checkpoint_interval_miles not in (10, 25, 50):
        raise CheckpointCalculationError(
            "checkpoint_interval_miles", "Choose 10, 25, or 50 miles."
        )
    if timezone.is_naive(departure_datetime):
        raise CheckpointCalculationError(
            "departure_datetime", "Departure datetime must include a timezone offset."
        )

    distance_tolerance = max(
        DISTANCE_TOLERANCE_METERS,
        distance_meters * DISTANCE_TOLERANCE_RATIO,
    )
    if abs(distance_meters - geometry_distance_meters) > distance_tolerance:
        raise CheckpointCalculationError(
            "distance_meters",
            "Route distance does not match the geodesic geometry within 5% or 100 m.",
        )

    interval_meters = checkpoint_interval_miles * METERS_PER_MILE
    checkpoint_distances = []
    next_distance = interval_meters
    while next_distance < geometry_distance_meters - CHECKPOINT_TOLERANCE_METERS:
        checkpoint_distances.append(next_distance)
        next_distance += interval_meters

    if (
        not checkpoint_distances
        or geometry_distance_meters - checkpoint_distances[-1]
        > CHECKPOINT_TOLERANCE_METERS
    ):
        checkpoint_distances.append(geometry_distance_meters)
    else:
        checkpoint_distances[-1] = geometry_distance_meters

    checkpoints = []
    for sequence_number, cumulative_distance in enumerate(
        checkpoint_distances, start=1
    ):
        if cumulative_distance >= geometry_distance_meters - CHECKPOINT_TOLERANCE_METERS:
            longitude, latitude = points[-1]
            cumulative_distance = geometry_distance_meters
        else:
            longitude, latitude = _position_at_distance(
                segments, cumulative_distance
            )

        elapsed_seconds = (
            duration_seconds * cumulative_distance / geometry_distance_meters
        )
        arrival = departure_datetime + timedelta(seconds=elapsed_seconds)
        checkpoints.append(
            {
                "checkpoint_id": f"checkpoint-{sequence_number}",
                "sequence_number": sequence_number,
                "cumulative_distance_miles": cumulative_distance / METERS_PER_MILE,
                "latitude": latitude,
                "longitude": longitude,
                "estimated_arrival_datetime": arrival.isoformat(),
            }
        )
    return checkpoints
