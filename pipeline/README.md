# Data pipeline

Builds and maintains the project's one database,
`data/generated/rgv-flood.sqlite3`. Every script here pulls its sources into
memory and writes straight to that database. Nothing is generated as loose data
files, and the app reads nothing else.

```bash
uv run --group pipeline python pipeline/build_all.py     # about 2 minutes once downloads are cached
```

The database is gitignored build output, so `build_all.py` must run once after a
clone before the app has anything to serve. It is safe to re-run at any time,
including while the app is running: each step replaces only its own tables, in
a single transaction.

## The central database

Every table is defined in `database.py`. Every query the app runs is in
`src/rgv_flood/data_access.py`.

| Table | One row per | Written by |
| --- | --- | --- |
| `layers` | map layer: title, description, source, limitation and links, its place in the layer panel (group, row, legend, sub-options), and the map-ready GeoJSON the browser draws (stored gzipped and sent as is) | `build_layers.py` |
| `layer_tiles` | vector tile (gzipped MVT, XYZ numbering) of a layer over 1 MB compressed | `build_layers.py` |
| `flood_events` | flood-type event in NOAA's Storm Events Database, 1996–2025, with NOAA's coordinate and the point the map plots | `build_events.py` |
| `flood_reports` | hand-curated local-news or government report tied to a flood | `build_events.py` |
| `weather_stations` | GHCN-Daily station used for a county | `build_events.py` |
| `weather_observations` | daily rain reading at a station, 1978–2025 | `build_events.py` |
| `rainfall_station_years` | station and year: days with a rain reading, total, wettest day, days over 2 inches | `build_history.py` |
| `rainfall_station_months` | station and month: days with a rain reading, total, wettest day (for the trends page) | `build_history.py` |
| `nfip_claims` | NFIP flood-insurance claim in the four counties, 1978 on | `build_history.py` |
| `nfip_policies_by_year` | county and year: NFIP policies in force, 2009 on | `build_history.py` |
| `places` | Census city, town or census-designated place in the four counties, with the county holding most of it (for the chatbot's place lookups) | `build_places.py` |
| `place_tracts` | place and census tract (2010 and 2023 vintages) with at least 20% of the tract inside the place | `build_places.py` |
| `place_aliases` | another spelling of a place's name, from `data/seed/place-aliases.csv` | `build_places.py` |
| `nws_flood_reports` | flood, flash flood, heavy rain or coastal flood report to NWS Brownsville, 2005 on | `build_history.py` |
| `news_articles` | water-related news story or official announcement, cleaned: headline, excerpt (at most 300 characters), county, city, topics, link | `build_news.py` |
| `news_article_copies`, `news_rejected` | stories cleaning merged into another outlet's copy, and stories that failed a check, whole, with the reason | `build_news.py` |
| `data_sources` | dataset loaded into the database: publisher, URL, when it was downloaded, how many records | every build script |
| `build_info` | `built_at`: when `build_all.py` last finished | `build_all.py` |
| `live_signals` | current official alert, road condition or county notice | `run_*.py`, while the app runs |
| `live_signal_runs`, `live_signal_tombstones` | bookkeeping for live-signal polls and expired signals | `run_*.py` |

Open the file with any SQLite tool to look around:

```bash
sqlite3 data/generated/rgv-flood.sqlite3 "select id, publisher, retrieved_at, record_count from data_sources"
```

## Where the data comes from

| Source | How the build gets it |
| --- | --- |
| NOAA Storm Events, NOAA GHCN-Daily | downloaded (`noaa.py`) |
| Overture Maps bridges and dams | downloaded (`overture.py`) |
| Hidalgo drainage district layers, FEMA NFIP claims, Census tracts, water lines and places, TWDB State Flood Plan, Harlingen and Brownsville drainage, NWS storm reports, FEMA flood photos on Wikimedia Commons | downloaded (`public_sources.py`) |
| FEMA NFHL, TWDB floodplain, Hidalgo 1981 FIRM, county boundaries | seed files in `data/seed/<county>/` |
| Curated local flood reports | seed file `data/seed/hidalgo/public-reports.ndjson` |
| NFIP policies per county and year | seed file `data/seed/nfip-policies-by-year.csv` (FEMA retired the source) |

**Download cache.** Downloads are kept in the gitignored `tmp/` folder exactly
as the publisher sent them, so a rebuild fetches only what is missing and works
offline once the cache is full. It is only a cache: delete `tmp/` and the next
build downloads everything again (about 400 MB). Nothing parsed or generated is
written there.

**Seed files.** `data/seed/` holds the few inputs no publisher offers as a
scripted download. They are the only data files in the repository; see
[data/seed/README.md](../data/seed/README.md) for what each one is.

## `build_events.py` — events, reports, weather

```bash
uv run python pipeline/build_events.py                       # ~12 s
```

Reads NOAA's yearly Storm Events files once for all four counties and keeps the
flood-type events (`noaa.py`), loads each county's GHCN-Daily stations and
readings, and adds the curated reports from the seed folder.

An event whose NOAA coordinate falls outside its own county's boundary is kept
but not plotted: `source_lon`/`source_lat` hold what NOAA published, `lon`/`lat`
are null, and `geometry_note` says why. Stations are listed in
`noaa_stations.py`. Local reports exist for Hidalgo only; the other three
counties have none because nobody has done that hand-curation pass yet.

## `build_history.py` — claims, policies, reported flooding, gauge years

```bash
uv run python pipeline/build_history.py
```

Loads every NFIP claim FEMA publishes for the four counties, the yearly policy
counts from the seed file, and the flood reports made to NWS Brownsville since
2005 (from the Iowa Environmental Mesonet archive; a report NWS re-issued is
kept once). Then works out each gauge's yearly totals from
`weather_observations`, so it runs after `build_events.py`. The app's
year-by-year page reads these tables; a gauge's year counts toward a year's
rain only if it reported on at least 330 days. `rainfall_station_months` is the
same per gauge and month for the trends page, where a gauge's month counts only
if it reported on at least 25 days.

`seed_nfip_policies.py` regenerates the policy seed file from a saved copy of
FEMA's retired v2 policies export; the build never runs it.

## `build_news.py` — water in the news

```bash
uv run python pipeline/build_news.py [--only news-krgv,news-tpr] [--limit N] [--list] [--offline]
```

Collects water-related news and official announcements from the Valley's publishers into `news_articles`.
"Water-related" is wide on purpose: **floods, rain, storms and hurricanes, drought and water supply, drainage
and water systems, and anything that says "water"**, in English and Spanish. Each story keeps the topics it
matched (`flood`, `rain`, `storm`, `drought`, `water_system`, `water`), so you can narrow it again.

Every source is read side by side (one thread each), back to the first story its sitemaps show: there is no date floor.
The four old newspaper sites that no sitemap lists any more are read from the Wayback Machine (last two rows). The last
column counts the cleaned stories kept, not what each archive holds: most of an archive is not about water.

| Source id | Publisher | How stories are listed | Stories kept · first to last (Nov 2026 build) |
| --- | --- | --- | --- |
| `news-krgv` | KRGV Channel 5 | `sitemap.xml` → `sitemap-news-N.xml`, not in date order; date from the sitemap | 2,347 · Dec 2016 to Oct 2026 |
| `news-myrgv` | The Monitor, Brownsville Herald, Valley Morning Star (`myrgv.com`) | WordPress sitemaps; date from the address, then the page | 1,173 · Jan 2016 to Oct 2026 |
| `news-valleycentral` | ValleyCentral (KVEO, KGBT) | one sitemap per day at `sitemap.xml?yyyy=&mm=&dd=` | 1,499 · Jul 2016 to Nov 2026 |
| `news-borderreport` | Border Report | the same, day by day | 19 · Oct 2019 to Nov 2026 |
| `news-foxrgv` | Fox RGV (KFXV) | WordPress/Yoast sitemaps | 448 · Mar 2024 to Oct 2026 |
| `news-riograndeguardian` | Rio Grande Guardian | one sitemap of every story | 157 · Mar 2008 to Jul 2025 |
| `news-progresstimes` | Progress Times (Pharr, San Juan, Alamo) | WordPress sitemaps | 157 · Mar 2014 to Aug 2026 |
| `news-pispp` | Port Isabel-South Padre Press | sitemaps | 105 · May 2011 to May 2026 |
| `news-texasborderbusiness` | Texas Border Business | Yoast sitemaps | 307 · Sep 2013 to Nov 2026 |
| `news-tpr` | Texas Public Radio | one sitemap a month, `sitemap-YYYYMM.xml` | 17 · Jun 2018 to Jun 2026 |
| `news-texastribune` | The Texas Tribune | Yoast sitemaps | 7 · Nov 2014 to Aug 2026 |
| `official-cameroncounty`, `official-pharr`, `official-ibwc` | Cameron County, City of Pharr, International Boundary and Water Commission | WordPress sitemaps | 23, 19 and 1 · Jun 2018 to Oct 2026 |
| `news-wayback-themonitor`, `-brownsvilleherald`, `-valleymorningstar` | The Monitor, Brownsville Herald, Valley Morning Star, before they moved to `myrgv.com` | Wayback Machine index, copies made up to 2015 | 43, 26 and 17 · Oct 2003 to Aug 2012 |
| `news-wayback-krgv` | KRGV's old site (`/2005/8/31/4232/Headline` addresses) | the same, copies made up to 2016 | 33 · Aug 2005 to Dec 2014 |

`python pipeline/build_news.py --list` prints the ids. Outlets that cover far more than the Valley (Border Report,
Texas Public Radio, the Texas Tribune) are only read for a story whose address names a Valley place.

**Steps for each story**

1. Skip it if its sitemap title, or the headline made from its address, has no water word. That is most of them;
   they are never downloaded.
2. Download the page through `news_fetch.Fetcher` (below), reading only the first 200 KB, which holds the headline and description.
3. Keep it only if the text has a water word **and** names a Valley town, a county, or the Valley as a whole
   (`news_match.py`; city names are case-sensitive, so "mission statement" is not Mission, and "Silicon Valley" is not the Valley).
   A story that names only the whole Valley has no `county` and shows under every county.

**Dates.** A story is dated only by its page (`article:published_time`, structured data, an itemprop), the sitemap's own
publication date, or the day in its address. Never by a sitemap's `<lastmod>` (that is when it was last edited), never by a
`<time>` tag (pages list other, newer stories in widgets), and never by when the Wayback Machine copied it: a story with no
date of its own is skipped. This rule dropped El Periódico USA (McAllen) from the roster: its pages carry no date at all, only
sidebar widgets, so its 18 matching stories could only have been given today's date. Its WordPress API could supply real dates;
that source has not been built.

**Nexstar's sites (ValleyCentral, Border Report) refuse our crawler.** Every article answers "403 Forbidden" to a crawler that
identifies itself, although robots.txt allows crawling. We do not disguise the crawler to get past that. For these two, a
story is its address, its day (from that day's sitemap) and a headline made from the address (`headline_from = address`,
no description). ValleyCentral's local-news and weather sections are accepted without a named town.

**The Wayback Machine** (`news_wayback.py`) holds copies of the old Monitor, Brownsville Herald, Valley Morning Star and
KRGV pages, back to the mid-2000s. For each old site the build asks the archive's index (the CDX server) for the pages that
loaded (HTTP 200, HTML) and whose *address* has a water word, which works because these papers put the headline's first words
in the address (`/articles/alamo-27894-body-canal.html`). Only the first copy of each address is read, addresses with a `?` query
(comment and mobile variants) and pictures are left out, and the same story under two address forms is read once.
The page is fetched as the publisher served it (the archive's `id_` form) and its headline and `publication_date` are read from the
page, or the day is taken from the address (KRGV's). **A story with no date of its own is skipped: nothing is dated by the day
the archive copied it.** The stored link goes to the archived copy, since the publisher's address no longer works. The old
pages' descriptions only repeat the headline and its tags, so no excerpt is stored, and a story is kept only if its headline
names a Valley place. Each site stops where its live sitemaps begin (the three papers at the end of 2015, because `myrgv.com`
begins in 2016; KRGV at the end of 2016), so no story is listed twice. The archive is one host and is asked for one page every
2.5 seconds, slower if it asks us to slow down. Their publisher names end in "(via Wayback Machine)".

**Cleaning** (`news_clean.py`) runs on every story just before it is stored, and nothing in it rewrites a headline or an excerpt:

1. *Tidy.* HTML codes left in text (`&hellip;`) are decoded, spaces are evened out, and an outlet's own name is cut from the end
   of its headlines (`... | FOX RGV`, `... - Rio Grande Guardian`; only those outlets, only their own names).
2. *Check.* A story is rejected for a date that is unreadable, before 1990 or in the future (`bad_date`), a headline under 12
   characters (`short_headline`), or a water match that is only the river's name in a place name (`place_name_only`).
   "Rio Grande Valley" and "Rio Grande City" are not water words, so they neither match a story nor give it the `water_system`
   topic (`news_match.PLACE_NAME_TERMS`); in a sample this was the only match for a third of all stories (a sentencing, a sports
   roundup, a flu death).
3. *Blank.* A description a site puts on three or more of its own stories is the site's, not the story's, so it is dropped (never replaced).
4. *Merge.* The same headline (ignoring case and punctuation) within three days is one story: the publisher's own headline beats one
   made from an address, then one with an excerpt, then the earlier. The rest go to `news_article_copies`, so every outlet is still cited.
   The same headline more than three days apart (a recurring flood advisory) is a new story.

Merged copies and rejected stories go to `news_article_copies` and `news_rejected` **as whole rows, with the reason**, so nothing is
lost. Every build judges them again together with the stored stories, so a copy whose partner is gone becomes a story again, a
`--only` run gives the same result as a full one, and changing a rule needs no new crawl: `build_news.py --offline` rebuilds from the
downloaded pages without touching the network. Each source's `data_sources` note says how many of its stories were merged or rejected.

**What is stored:** the headline, the first 300 characters of the page's own description, the link, publisher, day,
county and city, topics, and any streets or waterways named. **Never article text**, and no coordinates.

**The fetcher is built for a long crawl** (`news_fetch.py`): robots.txt and `Crawl-delay` obeyed (a host asking for more than
30 seconds is skipped); one request at a time to each host, at least a second apart (the Wayback Machine, 2.5 seconds), while
different hosts run in parallel; a host that answers 401/403 five times in a row is left alone for the run; a 429/503 is retried
once after the wait the server asks for, and a host that says it twice in a row is then asked half as often (up to 30 seconds
apart); pages that do not exist (404) are remembered; every page is cached gzip-compressed in `tmp/news/`, so a
rerun reads the cache, and `--offline` guarantees no request is made.

**Running it.** The first run downloads tens of thousands of pages and takes hours. Stop it any time (Ctrl+C) and run it
again: nothing is lost, and a stopped run writes nothing. A progress line prints every minute. `--limit N` is a dry run
that stops after N new downloads and writes nothing; `--only` runs some sources and leaves the others' rows in place.
A publisher that gave nothing this time (down, or its sitemap changed) keeps the stories it had.

Each source gets a `data_sources` row: how many stories it listed, how many were kept, and what was skipped and why.

**Limits.** A water word is a broad net ("water", "storm", "canal"), so some stories are only loosely about water; the
topics let you tell. Before 2016 only the four Wayback sites above are covered: ValleyCentral's old KVEO and KGBT addresses
carry a number and no words (`story.aspx?id=...`), so the archive's index cannot be asked for water stories there, and
Common Crawl's index (another archive) did not answer when this was built. A copied page is only as dated as the page
itself, and the archive holds some of each old site's pages, not all of them. Streets and waterways named in a headline are approximate. Terms of service
were not reviewed: robots.txt allows crawling, which is not permission to republish, so only short excerpts and links are kept.

## `build_layers.py` — map layers

```bash
uv run --group pipeline python pipeline/build_layers.py      # ~90 s
```

For each hazard layer in the seed folder: reprojects to EPSG:4326, clips FEMA
NFHL to the true county boundary, assigns `relative_class` from
`rgv_flood.severity`, dissolves adjacent same-class polygons, and simplifies
geometry. Bridges are kept as individual features (no severity, no
dissolve) and only where they touch a county's real boundary, since the
bounding box used to query Overture also covers a strip of Mexico.

| `layers.id` | From |
| --- | --- |
| `county-boundaries` | TIGER county polygons, all four counties |
| `fema-nfhl` | FEMA NFHL — Cameron, Starr, Willacy |
| `hidalgo-firm-1981` | Hidalgo County DD No. 1 digitized 1981 FIRM |
| `twdb-cursory-1in100` / `-1in500` | TWDB 2025 cursory floodplain, all four |
| `overture-bridges` | Overture Maps |
| `waterways` | Census TIGER 2023 linear water: drains, canals, resacas and creeks, all four, except lines a local layer already maps |
| `flood-infrastructure` | TWDB State Flood Plan: dams, levees, sea walls, storm drains, low-water crossings, coastal works; plus named Overture dams the plan lacks |
| `city-drainage` | Harlingen storm ditches, ponds and sewers; Brownsville drainage ditches |
| `hcdd1-flood-extents`, `-flood-photos`, `-drainage`, `-bond-projects` | Hidalgo drainage district's published layers |
| `fema-flood-photos` | FEMA's flood photos on Wikimedia Commons, one point per town a caption names (Census place point) |
| `flood-projects` | TWDB State Flood Plan: ongoing and recommended flood projects |
| `nws-flood-reports` | the `nws_flood_reports` table, as points |
| `nfip-claims-by-tract` | FEMA NFIP claims per census tract |

The code is split by concern: `build_layers.py` (hazard and infrastructure
builders, and the layer-id → builder table that drives `main()`),
`evidence_layers.py` (drainage-district and insurance-claims layers),
`regional_layers.py` (the State Flood Plan, Census water, city drainage and NWS
report layers, each labelled with the county holding it), and
`layer_meta.py` (descriptions, limitations and links to each publisher's own
map).

Flood photos carry a `photo_url` wherever the drainage district publishes the
image (as an ArcGIS attachment). Only the listing of attachments is downloaded;
the images stay on the district's server and the map links to them.

**Where sources overlap, one is kept.** A Census water line that runs along a
drainage-district channel or a Harlingen or Brownsville ditch for 80% of its
length is left out, since the local line carries the ditch's name and owner.
An Overture dam within about 300 m of a State Flood Plan dam is the same dam;
Overture adds only named dams the plan lacks. The plan's lakes (listed as
ponds), parks, wetlands and "otherwise protected areas" are not flood works and
are left out. GHCN-Daily readings are kept for rain only: nothing reads
temperature or wind.

**Hidalgo modeled susceptibility.** After the ordinary map-layer build,
`build_all.py` publishes `hidalgo-modeled-susceptibility` separately. Its v2
TWDB High, Moderate, and Low classes fill only the white gaps in the displayed
1981 FIRM coverage within Hidalgo County; all existing historic polygons are
excluded. To rebuild only this modeled layer, run:

```bash
uv run --group pipeline python pipeline/publish_hidalgo_susceptibility.py
```

The frozen FIRM source is a publication mask, not classification or training
truth. See [the gap-coverage decision](../docs/adr/0002-hidalgo-susceptibility-fills-historic-gaps.md).

**Vector tiles.** A layer whose gzipped GeoJSON is over 1 MB (today the two
TWDB layers) is also cut into vector tiles, zoom 7 to 14, by GDAL
(`layer_tiles.py`), and the app serves those instead of the whole file.

**The layer panel.** `layer_meta.py`'s `PANEL` table gives each layer its group,
row, short label and legend; layers sharing a row (TWDB 1% and 0.2%) become that
row's sub-options, and `PARTS` adds sub-options within one layer (Hidalgo photos
you can open, photo locations).

The database runs in WAL mode, so the app's readers never wait on the
live-alert refresher's writes; `build_all.py` folds the WAL in before it compacts.

If a publisher can't be reached and its files aren't cached, that one layer is
left out, the rest are still written, and the script exits with an error naming
the missing layer.

Needs `OGR_GEOJSON_MAX_OBJ_SIZE=0` (the script sets it) — a few FEMA polygons
exceed GDAL's default per-feature size cap.

## Live signals

`run_nws.py`, `run_hidalgo_rss.py` and `run_drivetexas.py` each poll one official
source and update the `live_signals` table through `live_signals.py`
(`LiveSignalStore`). The app runs all three on a timer; each can also be
run by hand, and takes `--output` to write to a different database file.
`run_live_signal_fixture.py` loads the test fixture instead of a live source.

## Shared helpers

| Module | What it holds |
| --- | --- |
| `database.py` | Every table definition, and how a build script replaces its tables |
| `paths.py` | Where things live: the database, the seed folder, the download cache |
| `net.py` | HTTP GET for bytes, text and JSON, plus resumable downloads with retries |
| `jsonio.py` | Reading NDJSON, canonical (sorted, compact) JSON, GeoJSON feature collections |
| `rgv_flood.counties` | The four counties: slugs, FIPS codes, names, bounding box (shared with the app) |

## Conventions

- Reproject everything to EPSG:4326.
- Simplify geometry only where visual meaning is retained.
- Every hazard feature keeps `source`, `original_category`, and `relative_class`.
- Never invent a coordinate. NOAA rows with an obviously wrong `BEGIN_LON/LAT`
  keep the record and drop the plotted point rather than guessing a location.
- Keep what the publisher sent: values are stored without unit conversion, and
  a source's own classification (such as NOAA's event type) is used as is.
