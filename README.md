# HaulShield — Weather-Aware Truck Routing

Plan truck trips using real driving-route alternatives, hourly checkpoint
weather, load-aware risk calculations, and a deterministic route recommendation.
The React frontend and Django REST API run independently and exchange data
through JSON endpoints.

## Live deployment

- **Frontend (Vercel):** https://haul-shield.vercel.app
- **Backend API (Render):** https://haulshield-h9mv.onrender.com/api/health/
- **Repository:** https://github.com/Rajeswaran-D/HaulShield

> **Note:** Render's free tier may take ~30–50 seconds to wake up on the first
> request after inactivity.

## Architecture and technology

- **Frontend:** React, Vite, Tailwind CSS, and MapLibre GL JS.
- **Backend:** Python, Django, Django REST Framework, and SQLite for local
  development.
- **Routing/geocoding:** TomTom Search API and Orbis Routing API, called only
  by the backend.
- **Weather (3-provider global fallback chain):** WeatherAPI (primary, 1-hour
  resolution with nearest-hour matching for `:30` / `:45` UTC-offset timezones)
  → OpenWeatherMap `/data/2.5/forecast` (secondary, 3-hour buckets covering
  days 1–5) → Open-Meteo Forecast API (tertiary batched fallback), called only
  by the backend with coordinate-level caching and concurrent deduplication.
- **Backend modules:** `routing` handles geocoding/routes/checkpoints, `weather`
  retrieves checkpoint forecasts, and `risk` calculates route risk and
  recommendations.
- The application has no persistent user data or domain models. SQLite is
  currently only the configured Django database; it is not used to store trip
  results.

## Requirements

- Node.js and npm
- Python 3.10+
- A TomTom API key (`TOMTOM_API_KEY`) for live geocoding and route alternatives
- Optional `WEATHERAPI_KEY` and `OPENWEATHER_API_KEY` for higher-reliability
  global weather coverage ahead of Open-Meteo fallback

## Quick start (Windows)

After completing the one-time Backend and Frontend setup below, start both
servers from the project root:

```powershell
.\start.bat
```

This opens separate backend and frontend terminals. The dashboard is at
`http://127.0.0.1:5173`; Django's health endpoint is at
`http://127.0.0.1:8000/api/health/`.

## Backend

From the project root, create a virtual environment and install dependencies:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env -NoClobber
python manage.py runserver
```

The backend listens at `http://127.0.0.1:8000`. Its health check is
`http://127.0.0.1:8000/api/health/`. Add your TomTom key to `backend/.env` as
`TOMTOM_API_KEY=...`; the key is only used by the backend and must not be added
to frontend environment variables.

`backend/.env.example` lists the backend settings. For production,
`DJANGO_DEBUG` must be `false`, `DJANGO_SECRET_KEY` must be a unique secret,
`DJANGO_ALLOWED_HOSTS` must contain the backend hostname, and
`CORS_ALLOWED_ORIGINS` must contain the exact frontend origin(s). Do not commit
`backend/.env` or paste secrets into source files, browser tools, or frontend
configuration.

### Routing API

Geocode a place name:

```http
POST /api/routes/geocode/
Content-Type: application/json

{"location": "London"}
```

Successful response:

```json
{"data": {"latitude": 51.5072, "longitude": -0.1276, "display_name": "London, United Kingdom"}}
```

Request up to three driving routes (the primary route plus up to two
alternatives). The existing endpoint accepts latitude and longitude fields.
The backend converts them to GeoJSON `[longitude, latitude]` coordinates for
TomTom Orbis Routing API v3.

The backend uses TomTom Search API v2 for geocoding and TomTom Orbis Routing
API v3 for routes. Orbis v3 uses `maxPathAlternativeRoutes` in the request body
instead of the retired `maxAlternatives` query parameter; it also requires the
`TomTom-Api-Version`, `TomTom-Api-Key`, and `Attributes` headers. The geocoding
Search API uses the `key` query parameter. TomTom's route geometry is returned
as GeoJSON and normalized to the existing response contract; route summaries
retain TomTom's fields and include the legacy `distance` and `duration` aliases.

```http
POST /api/routes/alternatives/
Content-Type: application/json

{"origin": {"latitude": 51.5, "longitude": -0.1}, "destination": {"latitude": 51.52, "longitude": -0.12}}
```

Each route includes `route_id`, GeoJSON `geometry`, `distance_meters`,
`distance_miles`, `duration_seconds`, `duration_minutes`, and the provider's
`summary`. Successful responses use a `data` object; errors use an `error`
object with a stable `code` and safe `message`.

Example response:

```json
{
  "data": {
    "routes": [
      {
        "route_id": "route-1",
        "geometry": {"type": "LineString", "coordinates": [[-0.1, 51.5], [-0.12, 51.52]]},
        "distance_meters": 16093.44,
        "distance_miles": 10.0,
        "duration_seconds": 1800,
        "duration_minutes": 30.0,
        "summary": {"distance": 16093.44, "duration": 1800}
      }
    ]
  }
}
```

### Checkpoints and ETA

`POST /api/routes/checkpoints/` accepts a route's Phase 2 GeoJSON geometry,
`distance_meters`, `duration_seconds`, a timezone-aware ISO 8601
`departure_datetime`, and `checkpoint_interval_miles` (10, 25, or 50). It
returns the unchanged geometry, checkpoint locations and cumulative distances,
and estimated arrival times. Geometry length is measured on WGS84 geodesics;
the reported route distance must match within 5% or 100 meters, whichever
tolerance is larger.

Phase 2 does not return routing steps or step durations. Checkpoint ETAs
therefore use a distance-proportional estimate: elapsed time is the route's
total duration multiplied by the fraction of geodesic route distance traveled.
This assumes uniform average speed along the route; it is not a traffic-aware
or per-road-segment ETA. The departure timezone offset is retained in each
arrival timestamp.

```json
{
  "geometry": {"type": "LineString", "coordinates": [[0, 0], [0.359326, 0]]},
  "distance_meters": 40000,
  "duration_seconds": 3600,
  "departure_datetime": "2026-01-01T08:00:00+05:30",
  "checkpoint_interval_miles": 10
}
```

Successful responses contain `data.geometry`, `data.eta_method` and a
`data.checkpoints` array with checkpoint ID, sequence, cumulative miles,
coordinates, and estimated arrival datetime.

### Weather at checkpoints

`POST /api/weather/checkpoints/` accepts generated checkpoint items using the
Phase 3 fields `checkpoint_id`, `sequence_number`, `latitude`, `longitude`,
and timezone-aware `estimated_arrival_datetime`. Up to 100 checkpoints are
sent together in one Open-Meteo Forecast API request.

```json
{
  "checkpoints": [
    {
      "checkpoint_id": "checkpoint-1",
      "sequence_number": 1,
      "latitude": 51.5,
      "longitude": -0.1,
      "estimated_arrival_datetime": "2026-01-01T15:45:00+05:30"
    }
  ]
}
```

The backend requests hourly `wind_speed_10m`, `rain`, and `snowfall` values in
UTC. Arrival times are matched to the beginning of their UTC hour (for example,
15:45 at `+05:30` uses the 10:00 UTC forecast); the chosen time is returned as
`forecast_timestamp`. Wind is converted from km/h to mph, rain from mm to
inches/hour, and snow from cm to inches/hour. Open-Meteo precipitation fields
are hourly accumulations, interpreted here as hourly rates for assessment
threshold comparisons.

Each checkpoint returns `weather_status` (`available` or `unavailable`), the
`open-meteo` source, converted values, and an optional `weather_error` code.
Missing values are `null`; forecast timestamps outside the returned window and
provider failures are not replaced with current or neighboring checkpoint
weather.

Example response:

```json
{
  "data": {
    "checkpoints": [
      {
        "checkpoint_id": "checkpoint-1",
        "sequence": 1,
        "latitude": 51.5,
        "longitude": -0.1,
        "estimated_arrival": "2026-01-01T15:45:00+05:30",
        "forecast_timestamp": "2026-01-01T10:00:00+00:00",
        "wind_mph": 6.21,
        "rain_in_per_hour": 0.0787,
        "snow_in_per_hour": 0.1969,
        "weather_status": "available",
        "weather_source": "open-meteo",
        "weather_error": null
      }
    ]
  }
}
```

### Weather risk calculation

`POST /api/risk/calculate/` accepts a Phase 2 route (`route_id`,
`distance_miles`), Phase 3 checkpoints, Phase 4 weather results, `load_weight_lb`,
and `sampling_interval_miles` (10, 25, or 50). Weather entries are matched to
checkpoints by ID; sequence, coordinates, and arrival times are validated.

```json
{
  "route": {"route_id": "route-1", "distance_miles": 10},
  "checkpoints": [
    {
      "checkpoint_id": "checkpoint-1",
      "sequence_number": 1,
      "cumulative_distance_miles": 10,
      "latitude": 51.5,
      "longitude": -0.1,
      "estimated_arrival_datetime": "2026-01-01T10:00:00+00:00"
    }
  ],
  "weather": {
    "checkpoints": [
      {
        "checkpoint_id": "checkpoint-1",
        "sequence": 1,
        "latitude": 51.5,
        "longitude": -0.1,
        "estimated_arrival": "2026-01-01T10:00:00+00:00",
        "forecast_timestamp": "2026-01-01T10:00:00+00:00",
        "wind_mph": 25,
        "rain_in_per_hour": 0.1,
        "snow_in_per_hour": 0,
        "weather_status": "available",
        "weather_source": "open-meteo",
        "weather_error": null
      }
    ]
  },
  "load_weight_lb": 30000,
  "sampling_interval_miles": 10
}
```

The response contains the original checkpoint and weather details plus
independent wind, rain, and snow risk levels, an overall checkpoint risk, and a
route summary with miles in each risk bucket.

Risk scores use `Low=1`, `Moderate=2`, `High=3`, `Severe=4`, and
`No Travel=5`. `average_risk_score` is weighted by represented route miles and
includes only checkpoints with available weather; it is `null` when no weather
is available. Unavailable miles are reported separately and never scored as
safe.

Checkpoint distance allocation follows checkpoint order: the first checkpoint
covers the route start through the next checkpoint's cumulative distance;
intermediate checkpoints cover their cumulative distance to the next; the
final checkpoint covers the remaining distance to the route total. A single
checkpoint represents the entire route. Category totals are rounded to
hundredths of a mile, with any rounding residual assigned to the largest
unrounded category so the buckets sum to the rounded route total.

### Route recommendations

`POST /api/routes/recommend/` accepts Phase 2 route alternatives and one
corresponding Phase 5 risk summary per route. Risk summaries are matched by
`route_id`; missing, duplicate, or mismatched IDs are rejected.

```json
{
  "routes": [
    {
      "route_id": "route-a",
      "distance_miles": 10,
      "duration_seconds": 3600,
      "summary": {"distance": 16093.44, "duration": 3600}
    }
  ],
  "risk_summaries": [
    {
      "route_id": "route-a",
      "risk_summary": {
        "low_miles": 8,
        "moderate_miles": 2,
        "high_miles": 0,
        "severe_miles": 0,
        "no_travel_miles": 0,
        "unavailable_miles": 0,
        "average_risk_score": 1.2,
        "total_route_miles": 10
      }
    }
  ]
}
```

The response includes `recommended_route_id`, `recommendation_status`,
`recommendation_reason`, and an ordered `route_comparison`. Eligible routes are
ranked using the exact assessment order: fewest Severe miles, fewest High
miles, lowest average risk score, then shortest duration. Complete ties retain
the original Phase 2 alternative order. Comparisons also preserve the original
route summary and full risk summary.

Only routes with zero No Travel miles and zero unavailable miles are eligible
for a definitive recommendation. Routes with No Travel or incomplete weather
coverage are marked ineligible and are not ranked as safe. If no eligible route
exists, `recommended_route_id` is `null`, and the status distinguishes
`no_safe_route` from `no_complete_weather_coverage`.

## Frontend

The React dashboard uses the existing Vite/Tailwind setup and MapLibre GL JS.
In a separate terminal, install dependencies and start Vite:

```powershell
cd frontend
npm install
npm run dev
```

The frontend listens at `http://localhost:5173`. During development, requests
to `/api` are proxied to the Django backend.

The optional `frontend/.env` controls the API origin:

```env
VITE_API_BASE_URL=/api
```

Keep `/api` for local Vite development. For a separately hosted frontend, set
`VITE_API_BASE_URL` to the public Django API origin ending in `/api` (for
example, `https://your-api.onrender.com/api`). This URL is public configuration,
not a secret. Never put the TomTom key in a `VITE_` variable.

The trip workflow calls the existing backend endpoints in sequence: geocode
origin and destination, request route alternatives, generate checkpoints,
retrieve weather, calculate risk for each route, and request a recommendation.
The browser never calls TomTom or Open-Meteo directly. Start Django and
configure `TOMTOM_API_KEY` in `backend/.env` to use live routing.

The map displays provider-returned GeoJSON routes and backend-generated
checkpoint coordinates. The forecast slider requests real checkpoint weather
for the selected route at the chosen hour after departure. Its precipitation
heat layer uses returned rain and snowfall amounts; it does not recalculate
route risk, which remains based on each checkpoint's estimated arrival time.
Weather outside the provider forecast window is shown as unavailable.

The existing weather and risk endpoints accept up to 100 checkpoints per
route. The frontend displays an explicit error if a generated route exceeds
that limit.

Run frontend validation and production build with:

```powershell
npm run test
npm run build
```

## Risk thresholds and load overrides

The backend classifies wind (mph), rain (inches/hour), and snow (inches/hour)
independently, then uses the highest severity for checkpoint risk. Boundaries
are: wind `<25` Low, `25–<35` Moderate, `35–<45` High, `45–<55` Severe, and
`≥55` No Travel; rain `<0.10` Low, `0.10–<0.25` Moderate, `0.25–<0.50` High,
`0.50–1.00` Severe, and `>1.00` No Travel; snow `<0.5` Low, `0.5–<1.0`
Moderate, `1.0–<2.0` High, `2.0–3.0` Severe, and `>3.0` No Travel.

Wind-only load overrides are: `≥55 mph` is No Travel for every load; `45–<55
mph` becomes No Travel when load is greater than 30,000 lb; and `35–<45 mph`
becomes Severe when load is greater than 40,000 lb. The recommendation engine
first excludes routes with No Travel miles or incomplete weather coverage, then
compares eligible routes by fewest Severe miles, fewest High miles, lowest
average risk score, and shortest duration, in that exact order.

## Deployment

The application is deployed across Vercel (frontend) and Render (backend):

- **Frontend:** https://haul-shield.vercel.app
- **Backend health check:** https://haulshield-h9mv.onrender.com/api/health/

### Django API on Render

The root `render.yaml` defines a Python web service rooted at `backend/`, uses
the Linux-only production dependencies in
`backend/requirements-production.txt` (including Gunicorn), and configures the
health check. Keep Windows development installs on `backend/requirements.txt`.
In Render:

1. Create a Blueprint from this repository and review the service settings.
2. Set `TOMTOM_API_KEY`, `WEATHERAPI_KEY`, and `OPENWEATHER_API_KEY` as secret
   environment variables.
3. Set `CORS_ALLOWED_ORIGINS` to the exact Vercel production origin, such as
   `https://haul-shield.vercel.app` (Vercel preview deployments for this
   project are permitted by `CORS_ALLOWED_ORIGIN_REGEXES` in `settings.py`).
4. Confirm Render's `RENDER_EXTERNAL_HOSTNAME` is present; Django adds that
   exact hostname to `ALLOWED_HOSTS`.
5. After deploy, verify `https://your-api.onrender.com/api/health/`.

Render's default filesystem is ephemeral. This application currently stores no
trips or other user data, so it does not require persistent SQLite storage. If
future features persist application data, provision managed PostgreSQL before
relying on storage; do not treat an ephemeral SQLite file as durable.

### React frontend on Vercel

1. Import the repository and set the Vercel project root to `frontend/`.
2. Use `npm run build` and the Vite default output directory `dist`.
3. Set `VITE_API_BASE_URL` in the required Vercel environments to the Render API
   URL ending in `/api`.
4. Confirm the Render `CORS_ALLOWED_ORIGINS` value matches the deployed
   frontend origin exactly.
5. Deploy and submit a real trip to verify the complete cross-origin workflow.

The frontend includes `frontend/vercel.json` for SPA fallback. The API base URL
is compiled into the public frontend bundle; it must contain only the API
address, never credentials. Keep `DJANGO_SECRET_KEY` and `TOMTOM_API_KEY`
exclusively in the backend hosting environment.

## Verification commands

From `frontend/`:

```powershell
npm test
npm run build
```

From `backend/`:

```powershell
python manage.py test
python manage.py check
python -m compileall -q config routing weather risk
```

## Known limitations

- Live route/geocoding and full end-to-end verification require a valid
  `TOMTOM_API_KEY` configured in the backend environment.
- TomTom may return fewer than three routes when fewer alternatives are
  available; the backend returns only routes actually supplied by the provider.
- WeatherAPI's free tier covers up to 3 local days (`days=3`), and
  OpenWeatherMap's free `/data/2.5/forecast` covers 5 days (120 hours) in
  3-hour slots. Open-Meteo covers up to 16 days but may rate-limit (HTTP 429)
  shared cloud egress IPs. Unavailable hours remain unavailable; the application
  never substitutes weather data or treats missing weather as Low risk.
- Checkpoint ETA is distance-proportional to the route's total duration, not a
  traffic-aware estimate. Load weight is forwarded to TomTom Orbis v3 as
  `vehicleWeightInKilograms` (for weight-restricted road routing) and also
  drives the wind load-override rules. Other physical truck dimensions (height,
  width, length, hazmat) are not yet modeled. Route weather and risk requests
  are limited to 300 checkpoints per route (up to ~3,000 miles at 10-mile
  spacing).
- OpenStreetMap raster tiles are fetched from the public tile service and
  require attribution; production usage should follow its tile usage policy.
- `manage.py check --deploy` reports that HSTS preload is not enabled. It is
  intentionally left off for the provider-assigned Render hostname; consider
  preload only after choosing a stable custom domain and verifying all its
  subdomains are HTTPS-only.

## Loom walkthrough outline (5–10 minutes)

1. **0:00–0:45 — Overview:** explain the React/Django split and that provider
   credentials stay server-side.
2. **0:45–1:45 — Plan a trip:** enter origin, destination, departure, load, and
   checkpoint interval; show form validation and loading/error feedback.
3. **1:45–3:00 — Alternatives:** compare route distance, duration, weather risk,
   eligibility, and the backend's recommendation reason.
4. **3:00–4:30 — Map:** select an alternative and checkpoint; inspect route
   highlighting, arrival time, forecast hour, and condition classifications.
5. **4:30–5:30 — Forecast slider:** change the 0–48-hour visualization and
   explain that it fetches weather separately without changing route risk.
6. **5:30–6:30 — Safety states:** show a real no-safe or incomplete-coverage
   result if one occurs; do not manufacture weather or label an ineligible
   route safe.
7. **6:30–7:30 — Boundaries:** mention hourly forecast availability, the
   distance-proportional ETA, and the requirement to follow posted road
   guidance. Do not display API keys during recording.
