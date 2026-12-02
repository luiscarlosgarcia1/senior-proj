# RGV Flood Impact Visualizer

CSCI 4390 Senior Project by Danny McClain and Luis Garcia. Faculty adviser: Sergei Chuprov.

A map for comparing flood-hazard information across Cameron, Hidalgo, Starr and Willacy counties: hazard zones,
drainage and flood-control works, recorded flooding, NOAA flood events, rainfall, local reports, live official alerts and
address search. Live at <https://rgvfloods.com>.

Educational and comparative only. Not for emergency routing, engineering, insurance, flood-depth estimates, or
flood-zone certification. Follow official emergency guidance.

## What it has

- **Map** (`/map`): flood-hazard, drainage, flood-photo and project layers, NOAA flood events with the rain around them,
  live alerts, address search, and links that share exactly what you see. Works on phones and tablets.
- **Claims** (`/claims`): flood-insurance claims beside rainfall, year by year since 1978.
- **Trends** (`/trends`): rain, flood events, NWS reports and news stories over time.
- **News** (`/news`): water-related stories from Valley outlets, searchable and filterable, beside rain, reports and claims.
- **Ask the data**: an optional chat box that answers questions with read-only queries; off unless configured.

More on each page in [docs/pages.md](docs/pages.md); the chat box in [docs/chat.md](docs/chat.md).

## Quick start

Needs Python 3.13+ and [uv](https://docs.astral.sh/uv/). From the repository root:

```bash
uv sync --group dev --group pipeline
uv run --group pipeline python pipeline/build_all.py
uv run dev
```

Open <http://127.0.0.1:8000>. `build_all.py` builds the database; it downloads about 400 MB into `tmp/` the first time and
is safe to run while the app is up. `uv run dev` fetches the pinned front-end files, rebuilds the stylesheet and reloads on
changes; `uv run serve` runs it as in production.

## How it is built

- **One FastAPI service** (Uvicorn): the pages, a typed JSON API (documented at `/docs`), vector tiles and static files.
- **One SQLite database**, `data/generated/rgv-flood.sqlite3`, built by `pipeline/` and opened read-only by the app.
- **Front end**: Jinja templates, Alpine.js, Tailwind CSS v4, MapLibre GL JS and Plotly.js. No Node and no JavaScript build
  step; third-party files are pinned by version and SHA-256 in `src/rgv_flood/vendor.lock.json`.
- **Deployment**: one Docker image with the database included; see [deploy/README.md](deploy/README.md).

The API, the database's tables and the settings (environment variables) are listed in [docs/reference.md](docs/reference.md).
The data sources, step by step, are in [pipeline/README.md](pipeline/README.md); the Hidalgo drainage district's feeds are in
[docs/hcdd1-data.md](docs/hcdd1-data.md).

## Development

```bash
uv run playwright install chromium   # once, for the browser tests
uv run pytest
uv run ruff check .
```

`tests/api/` covers every endpoint and page, `tests/browser/` runs the real app in Chromium, and the rest tests the
pipeline. Interface text lives in `src/rgv_flood/i18n/en.json`.

| Path | What it is |
| --- | --- |
| `src/rgv_flood/` | The app: `app.py`, `api/`, `data_access.py` (every query), `templates/`, `static/` |
| `pipeline/` | The build scripts and live-alert pollers |
| `tests/` | API, browser and pipeline tests |
| `deploy/`, `.github/workflows/` | Docker and server setup; CI and the monthly release |
| `data/seed/` | Seed files that no publisher offers as a scripted download |
| `data/generated/`, `tmp/` | The database and the download cache (not in Git) |

**Troubleshooting.** `uv` errors: run `uv sync --group dev --group pipeline` again. No styling: run `uv run dev` or
`uv run serve`. "No data yet": run `build_all.py`. A layer is missing after a build: its publisher was unreachable; the build
names it, so re-run. Live alerts missing: outages are logged and the rest of the app keeps working.

## Sources

Hazard data from FEMA, Hidalgo County Drainage District No. 1 and TWDB; drainage and flood works from TWDB's State Flood
Plan, Census TIGER/Line and the cities of Harlingen and Brownsville; events and weather from NOAA; reported flooding from NWS
(archived by Iowa Environmental Mesonet); insurance claims and policies from OpenFEMA; flood photos from Wikimedia Commons;
bridges and dams from Overture Maps Foundation; live alerts from NWS, TxDOT and Hidalgo County; basemaps from OpenFreeMap and
OpenStreetMap. News stories are linked to their publishers, never copied: the database keeps a headline and a short excerpt.

Contributions should keep source attribution and source-supplied geometry intact, include focused tests, never infer live
conditions, and never present this tool as emergency or regulatory guidance.

## License

Copyright 2026 Danny McClain and Luis Garcia. Released under the
[PolyForm Noncommercial License 1.0.0](LICENSE): you may use, study, change and share the code for any noncommercial purpose
(personal use, research, education, charities and the like), but not to make money from it. This is source-available, not
open source. The license covers this project's code only: the data belongs to the publishers listed above, and the
third-party libraries keep their own licenses. For other uses, contact the authors.
