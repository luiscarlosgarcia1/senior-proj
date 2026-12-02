# API, database and settings

The JSON endpoints, the database's tables and the environment variables. Back to the [README](../README.md).

## The API

Every page reads the same read-only JSON endpoints, documented with their exact
responses at `/docs`:

| Endpoint | Returns |
| --- | --- |
| `GET /api/v1/layers` | The layer panel: groups, layers, legends, sub-options, sources |
| `GET /api/v1/layers/{id}.geojson` | A layer's GeoJSON, sent pre-compressed |
| `GET /api/v1/tiles/{id}/{z}/{x}/{y}.pbf` | Vector tiles of the layers over 1 MB compressed (the two TWDB layers) |
| `GET /api/v1/events`, `/api/v1/events.geojson` | NOAA flood events, filterable by county, type and year |
| `GET /api/v1/events/{id}/context` | One event's gauge rain, curated reports, NWS reports and news stories |
| `GET /api/v1/rainfall-records` | The wettest single days at the gauges |
| `GET /api/v1/reports` | Curated local news and government reports |
| `GET /api/v1/news` | Water-related news stories and announcements, filterable by county, year, topic (flood, rain, storm, drought, water_system, water), kind (news, official) and publisher; a page at a time with `limit` (up to 200) and `offset` |
| `GET /api/v1/live-signals`, `/api/v1/live-signals.geojson` | Current official alerts and when they were last refreshed |
| `GET /api/v1/history` | Claims, payments, policies, rain and events, year by year |
| `GET /api/v1/news/explore` | Find stories: headline search, years, topics, kinds, outlets, language, only with excerpts, without rebuilt headlines (repeat a parameter for alternatives); a page of stories (of one month or year with `group` and `period`), the total, a count for every option and month |
| `GET /api/v1/news/patterns` | Places named again and again, water-service problems and each county's coverage in the filtered stories |
| `GET /api/v1/news/insights` | What the news archive shows from 2017 through last month against rain, NWS reports and claims: monthly series and rank correlations, surprising months, busiest days, coverage by county, recurring places, water-service problems by town, Spanish share; filter by county |
| `GET /api/v1/news/timeline` | Every day from `start` to `end` (at most a month) with that day's stories; filter by county |
| `GET /api/v1/trends` | Rain by year and month, flood events, NWS reports and news stories per year; filter by county and gauge |
| `POST /api/v1/chat`, `GET /api/v1/chat/status` | The data assistant: ask a question (read-only, limited per day) and see the messages left |
| `/auth/login`, `/auth/callback`, `/auth/logout` | Sign in with a UTRGV Microsoft account (browser redirects, not JSON) |
| `GET /api/v1/sources` | Every dataset's publisher, link, download date and size; the build date |
| `GET /api/v1/geocode?q=` | Address search, proxied to Nominatim (cached, one request a second upstream, 30 a minute per visitor) |
| `GET /health` | Status for Docker and Caddy; 503 when the database is missing |

The county filter is one of `cameron`, `hidalgo`, `starr`, `willacy`. JSON
responses carry ETags; layer files and tiles are cached by browsers and proxies.

## Data and database

Everything lives in `data/generated/rgv-flood.sqlite3`, built by
`pipeline/build_all.py`; see [pipeline/README.md](../pipeline/README.md) for each step.

| Table | Holds |
| --- | --- |
| `layers` | Every map layer: its description, its place in the layer panel, and the GeoJSON the map draws |
| `layer_tiles` | Vector tiles of the big layers |
| `flood_events` | Flood-type events from NOAA's Storm Events Database, 1996–2025 |
| `flood_reports` | Hand-curated local news and government flood reports |
| `nws_flood_reports` | Flooding reported to the National Weather Service in Brownsville, 2005 on |
| `news_articles` | Water-related news stories and official announcements from Valley publishers, cleaned: headline, short excerpt, county, city, topics, link (never the article text) |
| `news_article_copies` | The same story told by another outlet within three days of one in `news_articles`: kept so every outlet is cited, not counted twice |
| `news_rejected` | Stories that failed a check (bad date, near-empty headline, only a place name), whole, with the reason; the app never reads it |
| `weather_stations`, `weather_observations` | NOAA GHCN-Daily stations and their daily rain readings, 1978–2025 |
| `rainfall_station_years` | Each gauge's yearly rain, wettest day and days reported |
| `rainfall_station_months` | Each gauge's monthly rain, wettest day and days reported |
| `nfip_claims`, `nfip_policies_by_year` | Every NFIP flood-insurance claim since 1978; policies per county and year since 2009 |
| `data_sources` | Where each dataset came from and when it was downloaded |
| `build_info` | When the database was built |
| `live_signals` | Current official alerts, road conditions and notices, refreshed while the app runs |

The only data files in the repository are the seed files in `data/seed/`:
flood-hazard geometry, curated reports and yearly NFIP policy counts that no
publisher offers as a scripted download. See [data/seed/README.md](../data/seed/README.md).

## Configuration

Settings are environment variables, all optional:

| Variable | Default |
| --- | --- |
| `RGV_DATABASE` | `data/generated/rgv-flood.sqlite3` |
| `RGV_LIVE_SIGNALS_SCHEDULER_ENABLED` | `true` (refreshes alerts at startup and every interval) |
| `RGV_LIVE_SIGNALS_REFRESH_INTERVAL_SECONDS` | `900` |
| `RGV_LIVE_SIGNALS_SCHEDULER_LOCK_FILE` | next to the database (one refresher per host) |
| `RGV_BASEMAP_LIGHT_STYLE`, `RGV_BASEMAP_DARK_STYLE` | OpenFreeMap Positron and Dark |
| `RGV_GEOCODER_URL`, `RGV_GEOCODER_USER_AGENT` | Nominatim, with the project's name |
| `RGV_LOG_LEVEL` | `INFO` (one JSON log line per request) |
| `RGV_AZURE_OPENAI_*`, `RGV_MS_*`, `RGV_SESSION_SECRET`, `RGV_PUBLIC_URL`, `RGV_CHAT_USAGE_DATABASE` | The chat box and its sign-in; off unless set (see "Ask the data") |
