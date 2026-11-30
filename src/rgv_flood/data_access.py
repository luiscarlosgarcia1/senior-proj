"""Read-only access to the central database.

Every query the app runs is in this module. The database is what the offline
pipeline produced (map layers, flood events, reports, weather) plus the live
signals the scheduler keeps current; `pipeline/database.py` defines its tables.
The app reads no data files and does not fetch from FEMA, TWDB, Census, or news
sites at request time.
"""

from __future__ import annotations

import json
import math
import sqlite3
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from rgv_flood.counties import COUNTIES
from rgv_flood.db import Database

LAYER_COLUMNS = (
    "id, title, description, source, vintage, hazard_type, coverage, limitation, source_url, "
    "visualizations_json, feature_count, layer_group, panel_row, row_label, short_label, legend_json, "
    "parts_json, delivery, tiles_hash"
)
EVENT_COLUMNS = "id, county, date, date_end, type, location, precision, summary, source_url, geometry_note, lon, lat"
# How many of the wettest gauge-days the rainfall panel ranks.
RAINFALL_TOP_N = 15
# An event's rainfall and report context looks this many days either side of it.
# Daily rain totals usually run to a morning reading, so the rain that caused a
# flood is often booked to the following day.
CONTEXT_DAYS = 1
# How many gauges to show for an event that has a point to measure from.
NEAREST_GAUGES = 3
# News stories shown for an event: from the day before it began to a few days
# after it ended, since a story usually follows the flood it reports.
NEWS_DAYS_BEFORE = 1
NEWS_DAYS_AFTER = 3
NEWS_LIMIT = 200
NEWS_COLUMNS = (
    "id, publisher, source_url, headline, published_at, excerpt, county, counties, city, places, topics, kind, headline_from"
)
# A story that names only the Valley as a whole has no county; it belongs to every county's list.
NEWS_COUNTY = "(county = :county or ',' || counties || ',' like :like or county is null)"
NEWS_NAMES_COUNTY = "(county = :county or ',' || counties || ',' like :like)"


def _news_in(county_slug: str | None, *, valley_wide: bool = True) -> tuple[str, dict]:
    """(SQL condition, its parameters) for the news stories of one county; true for every story when there is none.
    `valley_wide` also counts the stories about the whole Valley, which name no county."""
    if not county_slug:
        return "1=1", {}
    return (NEWS_COUNTY if valley_wide else NEWS_NAMES_COUNTY), {"county": county_slug, "like": f"%,{county_slug},%"}


def _where(equals: dict[str, str | None]) -> tuple[str, tuple]:
    """A WHERE clause (and its parameters) for every column expression given a value."""
    wanted = {expression: value for expression, value in equals.items() if value}
    if not wanted:
        return "", ()
    return " where " + " and ".join(f"{expression} = ?" for expression in wanted), tuple(wanted.values())


# ---- map layers ----


def _layer(row: dict) -> dict:
    for name in ("visualizations", "legend", "parts"):
        row[name] = json.loads(row.pop(f"{name}_json"))
    return row


def available_layers(db: Database) -> list[dict]:
    """Every layer's descriptive metadata (not its geometry), in sidebar order."""
    return [_layer(row) for row in db.app_rows(f"select {LAYER_COLUMNS} from layers order by position")]


def layer_geojson_gzip(db: Database, layer_id: str, if_none_match: str = "") -> dict | None:
    """The layer's ETag and its FeatureCollection, gzipped exactly as the
    pipeline built it, in one query. `body` is None (the geometry isn't read)
    when `if_none_match` already names the ETag. None for an unknown layer."""
    rows = db.app_rows(
        """select etag, case when instr(:held, '"' || etag || '"') then null else geojson_gzip end as body
           from layers where id = :id""",
        {"id": layer_id, "held": if_none_match},
    )
    return rows[0] if rows else None


def layer_tile(db: Database, layer_id: str, z: int, x: int, y: int) -> dict | None:
    """{"data": one vector tile (gzipped MVT), or None where the layer has nothing}
    for a tiled layer; None for a layer that isn't tiled."""
    rows = db.app_rows(
        """select (select data from layer_tiles t where t.layer_id = l.id and z = ? and x = ? and y = ?) as data
           from layers l where l.id = ? and l.delivery = 'tiles'""",
        (z, x, y, layer_id),
    )
    return rows[0] if rows else None


# ---- flood events, reports, rainfall ----


def _events(db: Database, where: str = "", parameters: tuple = ()) -> list[dict] | None:
    query = f"select {EVENT_COLUMNS} from flood_events{where} order by date desc, id desc"
    return db.rows(query, parameters)


def flood_events(
    db: Database, year: str | None = None, county_slug: str | None = None, event_type: str | None = None
) -> list[dict]:
    """Event rows (newest first), optionally filtered to one year, county and/or type.

    ``lat`` / ``lon`` are None when the event has no point to fly the map to.
    """
    return _events(db, *_where({"substr(date, 1, 4)": year, "county": county_slug, "type": event_type})) or []


def flood_event_types(db: Database, county_slug: str | None = None) -> list[str]:
    where, parameters = _where({"county": county_slug})
    return [row["type"] for row in db.app_rows(f"select distinct type from flood_events{where} order by type", parameters)]


def flood_event_count(db: Database) -> int:
    rows = db.app_rows("select count(*) as total from flood_events")
    return rows[0]["total"] if rows else 0


def flood_event_years(db: Database, county_slug: str | None = None) -> list[str]:
    where, parameters = _where({"county": county_slug})
    rows = db.app_rows(f"select distinct substr(date, 1, 4) as year from flood_events{where} order by year desc", parameters)
    return [row["year"] for row in rows]


def flood_events_geojson(db: Database) -> dict | None:
    """Every event as a GeoJSON feature for the map (None before the first build)."""
    events = _events(db)
    if events is None:
        return None
    features = []
    for event in events:
        lon, lat = event.pop("lon"), event.pop("lat")
        geometry = {"type": "Point", "coordinates": [lon, lat]} if lat is not None else None
        features.append({"type": "Feature", "geometry": geometry, "properties": event})
    return {"type": "FeatureCollection", "features": features}


def flood_reports(db: Database, county_slug: str | None = None) -> list[dict]:
    """Local-news and local-government reports tied to documented flood events.

    Historical only — never live closure data. Each report carries its source
    URL and the date of the event it describes. Oldest first.
    """
    where, parameters = _where({"county": county_slug})
    return db.app_rows(f"select * from flood_reports{where} order by event_date, rowid", parameters)


def _inches(tenths_of_mm: float, digits: int) -> float:
    """GHCN-Daily stores rain in tenths of a millimetre."""
    return round(tenths_of_mm / 254.0, digits)


def rainfall_records(db: Database, county_slug: str | None = None) -> list[dict]:
    """The wettest single gauge-days on record (date, mm, inches, station):
    one county's own records when a county is given, otherwise the wettest
    across all four."""
    in_county, parameters = (" and s.county = ?", (county_slug,)) if county_slug else ("", ())
    wettest = db.app_rows(
        f"""select s.county, o.date, o.value as tenths_of_mm, s.name as station
            from weather_observations o join weather_stations s using (station_id)
            where o.element = 'PRCP' and o.value > 0{in_county}
            order by o.value desc, s.county, o.station_id, o.date
            limit ?""",
        (*parameters, RAINFALL_TOP_N),
    )
    days = []
    for row in wettest:
        tenths = row.pop("tenths_of_mm")
        days.append({**row, "mm": round(tenths / 10.0, 1), "inches": _inches(tenths, 1)})
    return days


# ---- what else is known about one flood event ----


def flood_event(db: Database, event_id: str) -> dict | None:
    rows = _events(db, " where id = ?", (event_id,))
    return rows[0] if rows else None


def _days_around(event: dict) -> tuple[date, date, date]:
    """(first day, the day the event began, last day) of an event's context window."""
    began = date.fromisoformat(event["date"])
    ended = date.fromisoformat(event["date_end"] or event["date"])
    return began - timedelta(days=CONTEXT_DAYS), began, max(began, ended) + timedelta(days=CONTEXT_DAYS)


def _km_between(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Great-circle distance (haversine)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((phi2 - phi1) / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def rainfall_near_event(db: Database, event: dict) -> dict:
    """Daily rain at gauges in the event's county, from the day before it began
    to the day after it ended.

    With a point to measure from, the nearest few gauges that reported are
    listed, nearest first; without one, every gauge in the county that reported.
    """
    first, began, last = _days_around(event)
    days = [first + timedelta(days=n) for n in range((last - first).days + 1)]
    readings = db.app_rows(
        """select s.station_id, s.name, s.lon, s.lat, o.date, o.value
           from weather_stations s cross join weather_observations o using (station_id)
           where s.county = ? and o.date between ? and ? and o.element = 'PRCP'""",
        (event["county"], first.isoformat(), last.isoformat()),
    )
    gauges: dict[str, dict] = {}
    for row in readings:
        gauge = gauges.setdefault(row["station_id"], {"name": row["name"], "distance_km": None, "by_day": {}})
        gauge["by_day"][row["date"]] = _inches(row["value"], 2)
        if event["lat"] is not None:
            gauge["distance_km"] = round(_km_between(event["lon"], event["lat"], row["lon"], row["lat"]))

    located = event["lat"] is not None
    ordered = sorted(gauges.values(), key=lambda g: (g["distance_km"], g["name"]) if located else (0, g["name"]))
    return {
        "days": [{"date": day.isoformat(), "label": f"{day:%b} {day.day}", "began": day == began} for day in days],
        "gauges": [
            {**gauge, "inches": [gauge["by_day"].get(day.isoformat()) for day in days]}
            for gauge in (ordered[:NEAREST_GAUGES] if located else ordered)
        ],
        "located": located,
    }


def reports_near_event(db: Database, event: dict) -> list[dict]:
    """Curated local reports from the event's county and the same days.

    Reports about one flood share a group. If a group's dates overlap the
    event's (give or take a day), the whole group is returned, so a report
    written days into a long flood still appears with the event that began it.
    Nothing links a report to one NOAA event, so this is a match on place and
    date, and the page says so.
    """
    first, _, last = _days_around(event)
    return db.app_rows(
        """with flood as (
             select coalesce(duplicate_group, id) as name,
                    min(event_date) as first_day,
                    max(coalesce(event_end, event_date)) as last_day
             from flood_reports where county = :county group by name
           )
           select r.* from flood_reports r
           join flood on flood.name = coalesce(r.duplicate_group, r.id)
           where r.county = :county and flood.first_day <= :last and flood.last_day >= :first
           order by r.event_date, r.rowid""",
        {"county": event["county"], "first": first.isoformat(), "last": last.isoformat()},
    )


def nws_reports_near_event(db: Database, event: dict) -> list[dict]:
    """Flooding reported to the National Weather Service in the event's county
    on the event's days (the same window as its rain and curated reports)."""
    first, _, last = _days_around(event)
    return db.app_rows(
        """select id, county, kind, reported_at, city, remark, source, magnitude, lon, lat
           from nws_flood_reports
           where county = ? and substr(reported_at, 1, 10) between ? and ?
           order by reported_at, id""",
        (event["county"], first.isoformat(), last.isoformat()),
    )


def _news_rows(db: Database, query: str, parameters: tuple | dict = ()) -> list[dict]:
    """News rows with `counties` as a list. Empty when the database was built
    before news existed (no such table)."""
    try:
        rows = db.app_rows(query, parameters)
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return []
    for row in rows:
        row["counties"] = [slug for slug in row["counties"].split(",") if slug]
        row["topics"] = [topic for topic in row["topics"].split(",") if topic]
    _attach_copies(db, rows)
    return rows


def _attach_copies(db: Database, rows: list[dict]) -> None:
    """Each story's `also_reported_by`: the other outlets that told the same story (cleaning's copies), each linked."""
    copies: dict[str, list[dict]] = {}
    ids = [row["id"] for row in rows]
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        try:
            found = db.app_rows(
                f"select article_id, publisher, source_url from news_article_copies where article_id in ({','.join('?' * len(chunk))})"
                " order by published_at, id",
                tuple(chunk),
            )
        except sqlite3.OperationalError as error:
            if "no such table" not in str(error):
                raise
            found = []
        for copy in found:
            copies.setdefault(copy.pop("article_id"), []).append(copy)
    for row in rows:
        row["also_reported_by"] = copies.get(row["id"], [])


def news_articles(
    db: Database, county_slug: str | None = None, year: int | None = None, topic: str | None = None, kind: str | None = None,
    publisher: str | None = None, limit: int = NEWS_LIMIT, offset: int = 0,
) -> list[dict]:
    """Water-related stories and announcements, newest first, `limit` of them after the first `offset`, optionally
    for one county (any story that names it, and the Valley-wide ones), year, topic, kind (news or official) or publisher."""
    county, parameters = _news_in(county_slug)
    conditions = [county]
    if year:
        conditions.append("substr(published_at, 1, 4) = :year")
        parameters["year"] = str(year)
    if topic:
        conditions.append("',' || topics || ',' like :topic")
        parameters["topic"] = f"%,{topic},%"
    if kind:
        conditions.append("kind = :kind")
        parameters["kind"] = kind
    if publisher:
        conditions.append("publisher = :publisher")
        parameters["publisher"] = publisher
    where = f" where {' and '.join(conditions)}"
    return _news_rows(
        db,
        f"select {NEWS_COLUMNS} from news_articles{where} order by published_at desc, id limit :limit offset :offset",
        parameters | {"limit": limit, "offset": offset},
    )


def news_near_event(db: Database, event: dict) -> list[dict]:
    """News stories that name the event's county and were published from the day
    before the event began to a few days after it ended, oldest first.

    Nothing links a story to one NOAA event, so this is a match on place and
    date, and the page says so.
    """
    began = date.fromisoformat(event["date"])
    ended = max(began, date.fromisoformat(event["date_end"] or event["date"]))
    county, parameters = _news_in(event["county"])
    return _news_rows(
        db,
        f"""select {NEWS_COLUMNS} from news_articles
            where {county}
              and substr(published_at, 1, 10) between :first and :last
            order by published_at, id""",
        parameters | {
            "first": (began - timedelta(days=NEWS_DAYS_BEFORE)).isoformat(),
            "last": (ended + timedelta(days=NEWS_DAYS_AFTER)).isoformat(),
        },
    )


# ---- provenance ----


def built_at(db: Database) -> str | None:
    """When the pipeline last finished building the database (None if unknown)."""
    try:
        return db.scalar("select value from build_info where key = 'built_at'")
    except sqlite3.OperationalError:  # a database built before build_info existed
        return None


def data_sources(db: Database) -> list[dict]:
    """Every dataset in the database: who published it, when it was fetched,
    how many records it holds. Events, weather and reports first, then layers."""
    return db.app_rows("select * from data_sources order by id like 'layer:%', dataset")


# ---- live signals ----

# Columns of the live_signals table that each consumer needs.
MAP_SIGNAL_COLUMNS = (
    "source", "native_id", "source_url", "source_publisher", "source_channel", "summary",
    "source_attributes_json", "county_slugs_json", "inclusion_basis", "source_geometry_json",
    "published_at", "effective_at", "source_updated_at", "expires_at", "first_seen_at",
    "last_seen_at", "retrieved_at",
)
SIDEBAR_SIGNAL_COLUMNS = (
    "source", "native_id", "source_url", "source_publisher", "source_channel", "summary",
    "county_slugs_json", "source_geometry_json", "geometry_absence_reason", "is_mappable",
    "published_at", "effective_at", "source_updated_at", "expires_at", "last_seen_at", "retrieved_at",
)


def _active_official_signals(db: Database,
    columns: tuple[str, ...], *, only_mappable: bool, order_by: str = ""
) -> list[dict] | None:
    """Active, official live signals (None if the database doesn't exist yet)."""
    return db.rows(
        f"select {', '.join(columns)} from live_signals "
        "where lifecycle_state = 'active' and provenance = 'official'"
        + (" and is_mappable = 1" if only_mappable else "")
        + (f" order by {order_by}" if order_by else ""),
    )


def active_official_signal_features(db: Database) -> dict | None:
    """Active official signals that carry source geometry, as GeoJSON for the map."""
    rows = _active_official_signals(db, MAP_SIGNAL_COLUMNS, only_mappable=True)
    if rows is None:
        return None
    features = []
    for row in rows:
        geometry = json.loads(row.pop("source_geometry_json"))
        row["source_attributes"] = json.loads(row.pop("source_attributes_json"))
        row["county_slugs"] = json.loads(row.pop("county_slugs_json"))
        features.append({"type": "Feature", "geometry": geometry, "properties": row})
    return {"type": "FeatureCollection", "features": features}


def active_official_signals(db: Database, county_slug: str | None = None) -> list[dict]:
    """Active official signals for the sidebar, including notices.

    Signals without source geometry stay in this list so the UI can link to
    them without inventing a map location.
    """
    rows = _active_official_signals(db,
        SIDEBAR_SIGNAL_COLUMNS, only_mappable=False, order_by="retrieved_at desc, source_publisher, summary"
    )
    signals = []
    for row in rows or []:
        row["county_slugs"] = json.loads(row.pop("county_slugs_json"))
        row["is_mappable"] = bool(row["is_mappable"])
        if county_slug is None or county_slug in row["county_slugs"]:
            signals.append(row)
    return signals


def live_signals_refreshed_at(db: Database) -> str | None:
    """When a live-alert poll last finished (None before the first one)."""
    return db.scalar("select max(completed_at) from live_signal_runs where is_complete = 1")


# ---- year by year: claims beside rainfall ----

# Claims start in 1978; so does every county's long rain record. The current
# year is left out until it is over.
HISTORY_FIRST_YEAR = 1978
# A gauge's year counts toward yearly rainfall only if it reported rain on at
# least this many days; otherwise missing days would read as dry ones.
COMPLETE_GAUGE_DAYS = 330


def _by_year(db: Database, query: str, county_slug: str | None, county_column: str = "county") -> dict[int, dict]:
    """Rows of a per-year query, keyed by year, optionally for one county."""
    where = f" and {county_column} = :county" if county_slug else ""
    rows = db.app_rows(query.format(where=where), {"county": county_slug, "first": HISTORY_FIRST_YEAR})
    return {row.pop("year"): row for row in rows}


def _ranks(values: list[float]) -> list[float]:
    """Ranks from 1, ties sharing the average of the ranks they span."""
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def rank_correlation(xs: list[float], ys: list[float]) -> float | None:
    """Spearman's rank correlation: how closely two series rise and fall
    together, from -1 to 1, without letting one extreme year dominate."""
    if len(xs) < 3:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    mean = (len(xs) + 1) / 2
    covariance = sum((a - mean) * (b - mean) for a, b in zip(rx, ry, strict=True))
    spread = (sum((a - mean) ** 2 for a in rx) * sum((b - mean) ** 2 for b in ry)) ** 0.5
    return round(covariance / spread, 2) if spread else None


def history_by_year(db: Database, county_slug: str | None, last_year: int) -> dict:
    """Every year from 1978 to `last_year`: flood-insurance claims and what they
    paid, policies in force, the year's rain and its wettest day."""
    claims = _by_year(db,
        """select year_of_loss as year, count(*) as claims,
                  sum(paid_building + paid_contents + paid_increased_cost_of_compliance) as paid
           from nfip_claims where year_of_loss >= :first{where} group by year_of_loss""",
        county_slug,
    )
    named = _by_year(db,
        """select year_of_loss as year, flood_event, count(*) as n from nfip_claims
           where year_of_loss >= :first and flood_event is not null{where}
           group by year_of_loss, flood_event order by n""",  # the last row per year wins: the biggest
        county_slug,
    )
    policies = _by_year(db, "select year, sum(policies) as policies from nfip_policies_by_year where 1=1{where} group by year", county_slug)
    rain = _by_year(db,
        f"""select r.year,
                   avg(case when r.days_reported >= {COMPLETE_GAUGE_DAYS} then r.total_tenths_mm end) as total_tenths_mm,
                   sum(r.days_reported >= {COMPLETE_GAUGE_DAYS}) as complete_gauges,
                   max(case when r.days_reported >= {COMPLETE_GAUGE_DAYS} then r.wettest_day_tenths_mm end)
                       as wettest_tenths_mm
            from rainfall_station_years r join weather_stations s using (station_id)
            where r.year >= :first{{where}} group by r.year""",
        county_slug,
        county_column="s.county",
    )

    years = []
    for year in range(HISTORY_FIRST_YEAR, last_year + 1):
        c, p, r = claims.get(year, {}), policies.get(year), rain.get(year, {})
        count = c.get("claims", 0)
        annual = r.get("total_tenths_mm") if r.get("complete_gauges") else None
        years.append({
            "year": year,
            "claims": count,
            "paid": round(c.get("paid") or 0),
            "flood_event": (named.get(year) or {}).get("flood_event"),
            "policies": p["policies"] if p else None,
            "claims_per_1000_policies": round(1000 * count / p["policies"], 1) if p and p["policies"] else None,
            "rain_inches": round(annual / 254, 1) if annual is not None else None,
            "complete_gauges": r.get("complete_gauges") or 0,
            "wettest_day_inches": round(r["wettest_tenths_mm"] / 254, 2) if r.get("wettest_tenths_mm") else None,
        })

    with_rain = [y for y in years if y["rain_inches"] is not None and y["wettest_day_inches"] is not None]
    worst = max(years, key=lambda y: y["claims"])
    return {
        "years": years,
        "totals": {
            "claims": sum(y["claims"] for y in years),
            "paid": sum(y["paid"] for y in years),
            "worst_year": worst["year"] if worst["claims"] else None,
            "worst_year_claims": worst["claims"],
            "worst_year_event": worst["flood_event"],
        },
        "correlation": {
            "years": len(with_rain),
            "with_annual_rain": rank_correlation([y["claims"] for y in with_rain], [y["rain_inches"] for y in with_rain]),
            "with_wettest_day": rank_correlation([y["claims"] for y in with_rain], [y["wettest_day_inches"] for y in with_rain]),
        },
    }


# ---- trends: every time series the trends page draws ----

TRENDS_FIRST_YEAR = 1996  # NOAA's flood events start here
NWS_FIRST_YEAR = 2005  # NWS Brownsville reports start here
# A gauge's month counts toward a monthly chart only if it reported rain on at
# least this many of its days (a year needs COMPLETE_GAUGE_DAYS).
COMPLETE_MONTH_DAYS = 25


class UnknownStation(ValueError):
    """The gauge isn't in the database, or isn't in the county asked for."""


def _counts_by_year(
    db: Database, query: str, parameters: tuple, first: int, last: int, group: str
) -> list[dict]:
    """Every year from `first` to `last` with its total and its counts by `group`
    (event type, report kind), a year with nothing in it included as zero."""
    by_year: dict[int, dict[str, int]] = {}
    for row in db.app_rows(query, parameters):
        by_year.setdefault(int(row["year"]), {})[row["name"]] = row["n"]
    return [
        {"year": year, "total": sum(by_year.get(year, {}).values()), group: dict(sorted(by_year.get(year, {}).items()))}
        for year in range(first, last + 1)
    ]


def _news_by_year(db: Database, county_slug: str | None, last_year: int) -> list[dict]:
    """Stories per year from the year of the earliest story (the archives begin in different years), or nothing
    when there is no news table or it is empty. A county's count includes the Valley-wide stories."""
    county, parameters = _news_in(county_slug)
    try:
        rows = db.app_rows(
            f"select substr(published_at, 1, 4) as year, count(*) as n from news_articles where {county} group by year", parameters
        )
        first = db.scalar("select min(substr(published_at, 1, 4)) from news_articles")
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return []
    if not first:
        return []
    counts = {int(row["year"]): row["n"] for row in rows}
    return [{"year": year, "count": counts.get(year, 0)} for year in range(int(first), last_year + 1)]


def _rain_years(db: Database, county_slug: str | None, station_id: str | None) -> list[dict]:
    if station_id:
        rows = db.app_rows(
            "select year, days_reported, total_tenths_mm, wettest_day_tenths_mm, days_over_2_inches "
            "from rainfall_station_years where station_id = ? order by year",
            (station_id,),
        )
        return [
            {
                "year": row["year"],
                "inches": _inches(row["total_tenths_mm"], 1),
                "wettest_day_inches": _inches(row["wettest_day_tenths_mm"], 2),
                "days_over_2_inches": float(row["days_over_2_inches"]),
                "complete": row["days_reported"] >= COMPLETE_GAUGE_DAYS,
            }
            for row in rows
        ]
    where, parameters = _where({"s.county": county_slug})
    rows = db.app_rows(
        f"""select r.year,
                   avg(case when r.days_reported >= {COMPLETE_GAUGE_DAYS} then r.total_tenths_mm end) as total,
                   max(case when r.days_reported >= {COMPLETE_GAUGE_DAYS} then r.wettest_day_tenths_mm end) as wettest,
                   avg(case when r.days_reported >= {COMPLETE_GAUGE_DAYS} then r.days_over_2_inches end) as over_2,
                   sum(r.days_reported >= {COMPLETE_GAUGE_DAYS}) as complete_gauges
            from rainfall_station_years r join weather_stations s using (station_id){where}
            group by r.year order by r.year""",
        parameters,
    )
    return [
        {
            "year": row["year"],
            "inches": _inches(row["total"], 1) if row["complete_gauges"] else None,
            "wettest_day_inches": _inches(row["wettest"], 2) if row["complete_gauges"] else None,
            "days_over_2_inches": round(row["over_2"], 1) if row["complete_gauges"] else None,
            "complete": bool(row["complete_gauges"]),
        }
        for row in rows
    ]


def _rain_months(db: Database, county_slug: str | None, station_id: str | None) -> list[dict]:
    """Monthly rain, or nothing in a database built before the monthly table existed."""
    try:
        return _rain_months_in(db, county_slug, station_id)
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return []


def _rain_months_in(db: Database, county_slug: str | None, station_id: str | None) -> list[dict]:
    if station_id:
        rows = db.app_rows(
            "select year, month, days_reported, total_tenths_mm as total from rainfall_station_months "
            "where station_id = ? order by year, month",
            (station_id,),
        )
        for row in rows:
            if row["days_reported"] < COMPLETE_MONTH_DAYS:
                row["total"] = None  # too few days reported to say how much rain fell
    else:
        where, parameters = _where({"s.county": county_slug})
        rows = db.app_rows(
            f"""select m.year, m.month, max(m.days_reported) as days_reported,
                       avg(case when m.days_reported >= {COMPLETE_MONTH_DAYS} then m.total_tenths_mm end) as total
                from rainfall_station_months m join weather_stations s using (station_id){where}
                group by m.year, m.month order by m.year, m.month""",
            parameters,
        )
    return [
        {
            "year": row["year"],
            "month": row["month"],
            "inches": _inches(row["total"], 2) if row["total"] is not None else None,
            "days_reported": row["days_reported"],
        }
        for row in rows
    ]


def trends(db: Database, county_slug: str | None, station_id: str | None, last_year: int) -> dict:
    """The series behind the trends page, for one county (or all four) and
    optionally one gauge: rain by year and by month, NOAA flood events, NWS flood
    reports and news stories per year.

    Raises UnknownStation if `station_id` isn't a gauge in that county.
    """
    where, parameters = _where({"county": county_slug})
    stations = db.app_rows(f"select station_id, name, county from weather_stations{where} order by name", parameters)
    if station_id and station_id not in {s["station_id"] for s in stations}:
        raise UnknownStation(station_id)

    return {
        "stations": stations,
        "station": station_id,
        "rain_years": _rain_years(db, county_slug, station_id),
        "rain_months": _rain_months(db, county_slug, station_id),
        "events_by_year": _counts_by_year(
            db,
            f"select substr(date, 1, 4) as year, type as name, count(*) as n from flood_events{where} group by year, type",
            parameters, TRENDS_FIRST_YEAR, last_year, "by_type",
        ),
        "nws_by_year": _counts_by_year(
            db,
            f"select substr(reported_at, 1, 4) as year, kind as name, count(*) as n from nws_flood_reports{where} "
            "group by year, kind",
            parameters, NWS_FIRST_YEAR, last_year, "by_kind",
        ),
        "news_by_year": (news := _news_by_year(db, county_slug, last_year)),
        "news_first_year": news[0]["year"] if news else None,
    }


# ---- what the news archive says, measured against the data ----

# Before 2017 every outlet's archive is thin (under 100 stories a year), so comparisons start here.
NEWS_ANALYSIS_FIRST_YEAR = 2017
# The topics that are about the weather itself, counted against rain, NWS reports and claims.
WEATHER_TOPICS = ("flood", "rain", "storm")
# Water words that report a problem with the water service, not a project or a plan.
WATER_PROBLEM_TERMS = frozenset((
    "boil water", "water outage", "water pressure", "water main", "water mains", "water line", "water lines", "sewage",
    "water restrictions", "water shortage", "water shortages", "water rationing",
))
BUSIEST_DAYS = 10
TOP_PLACES = 20
TOP_WATER_TOWNS = 15
SURPRISES = 6
TIMELINE_MAX_DAYS = 31
# A street or waterway that is only a kind of road, not a place.
VAGUE_PLACES = frozenset(("state highway", "highway", "expressway", "business"))
_SPANISH_WORDS = frozenset(("de", "la", "el", "los", "las", "en", "por", "para", "del", "se", "con", "y", "tras", "una",
                            "un", "al", "que", "su", "sus", "lluvias", "agua", "inundaciones", "condado", "ciudad"))
_ENGLISH_WORDS = frozenset(("the", "of", "in", "for", "to", "and", "after", "with", "on", "at", "from", "is", "are", "by",
                            "residents", "city", "county", "water", "flooding", "rain"))


def headline_is_spanish(headline: str) -> bool:
    """Whether a headline is in Spanish: more Spanish than English words, and at least two, so a place name alone
    ("La Joya", "Los Fresnos") does not count."""
    words = [word.strip(".,:;!?¿¡'\"()").lower() for word in headline.split()]
    spanish = sum(word in _SPANISH_WORDS for word in words) + sum(any(c in "áéíóúñ" for c in word) for word in words)
    english = sum(word in _ENGLISH_WORDS for word in words)
    return spanish >= 2 and spanish > english


def _months(first_year: int, through: date) -> list[str]:
    return [f"{year:04d}-{month:02d}" for year in range(first_year, through.year + 1) for month in range(1, 13)
            if (year, month) <= (through.year, through.month)]


def _count_by(db: Database, query: str, parameters: tuple | dict = ()) -> dict[str, int]:
    """{key: n} from a query that selects `key, n`; empty when the table is missing (an older database)."""
    try:
        return {row["key"]: row["n"] for row in db.app_rows(query, parameters)}
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return {}


def _weather_story() -> str:
    return "(" + " or ".join(f"',' || topics || ',' like '%,{topic},%'" for topic in WEATHER_TOPICS) + ")"


def _percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def _surprises(months: list[dict]) -> tuple[list[dict], list[dict]]:
    """Wet months the news hardly mentioned, and months heavy with weather news but little rain."""
    rainy = [m for m in months if m["rain_inches"] is not None]
    if len(rainy) < 10:
        return [], []
    rain = [m["rain_inches"] for m in rainy]
    news = [m["stories"] for m in rainy]
    wet, rain_middle = _percentile(rain, 0.9), _percentile(rain, 0.5)
    loud, news_middle = _percentile(news, 0.9), _percentile(news, 0.5)
    wet_quiet = sorted((m for m in rainy if m["rain_inches"] >= wet and m["stories"] <= news_middle), key=lambda m: -m["rain_inches"])
    loud_dry = sorted((m for m in rainy if m["stories"] >= loud and m["stories"] and m["rain_inches"] <= rain_middle),
                      key=lambda m: -m["stories"])
    return wet_quiet[:SURPRISES], loud_dry[:SURPRISES]


def news_insights(db: Database, county_slug: str | None, through: date) -> dict:
    """What the news archive shows from NEWS_ANALYSIS_FIRST_YEAR to `through`, set against the measurements:
    weather stories per month beside rain, NWS flood reports and flood-insurance claims (and how closely they move
    together), the busiest news days, each county's coverage against its claims and reports, the streets and waterways
    named again and again, water-service problems town by town, and how many headlines are in Spanish.

    Counts are of what the outlets published, not of what happened; the page says so."""
    first = NEWS_ANALYSIS_FIRST_YEAR
    empty = {"first_year": first, "months": [], "correlation": None, "wet_quiet": [], "loud_dry": [], "busiest_days": [],
             "coverage": [], "places": [], "water_systems": [], "languages": {"spanish": 0, "english": 0}}
    try:
        db.app_rows("select 1 from news_articles limit 1")
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return empty
    since, until = f"{first}-01-01", through.isoformat()
    where, parameters = _news_in(county_slug)
    window = {"since": since, "until": until + "T99"}  # a time on the last day still counts
    in_window = "published_at >= :since and published_at <= :until"

    stories = _count_by(db, f"""select substr(published_at, 1, 7) as key, count(*) as n from news_articles
                                where {where} and {_weather_story()} and {in_window} group by key""", parameters | window)
    county = {"county": county_slug} if county_slug else {}
    nws = _count_by(db, "select substr(reported_at, 1, 7) as key, count(*) as n from nws_flood_reports"
                        + (" where county = :county" if county_slug else "") + " group by key", county)
    claims = _count_by(db, "select substr(date_of_loss, 1, 7) as key, count(*) as n from nfip_claims where date_of_loss is not null"
                           + (" and county = :county" if county_slug else "") + " group by key", county)
    rain = {f"{m['year']:04d}-{m['month']:02d}": m["inches"] for m in _rain_months(db, county_slug, None)}
    months = [{"month": key, "stories": stories.get(key, 0), "rain_inches": rain.get(key), "nws_reports": nws.get(key, 0),
               "claims": claims.get(key, 0)} for key in _months(first, through)]

    rainy = [m for m in months if m["rain_inches"] is not None]
    following = [(m["rain_inches"], months[i + 1]["stories"]) for i, m in enumerate(months[:-1]) if m["rain_inches"] is not None]
    correlation = {
        "months": len(months),
        "rain_months": len(rainy),
        "rain": rank_correlation([m["stories"] for m in rainy], [m["rain_inches"] for m in rainy]) if len(rainy) >= 12 else None,
        "rain_next_month": rank_correlation([s for _, s in following], [r for r, _ in following]) if len(following) >= 12 else None,
        "nws": rank_correlation([m["stories"] for m in months], [m["nws_reports"] for m in months]),
        "claims": rank_correlation([m["stories"] for m in months], [m["claims"] for m in months]),
    }
    wet_quiet, loud_dry = _surprises(months)

    rows = db.app_rows(f"""select id, publisher, source_url, headline, published_at, county, counties, city, places,
                                  matched_terms, topics from news_articles
                           where {where} and {in_window} order by published_at, id""", parameters | window)
    spanish = sum(headline_is_spanish(row["headline"]) for row in rows)
    return {
        "first_year": first,
        "months": months,
        "correlation": correlation,
        "wet_quiet": wet_quiet,
        "loud_dry": loud_dry,
        "busiest_days": _busiest_days(rows),
        "coverage": _coverage(db, since, until),
        "places": _recurring_places(rows),
        "water_systems": _water_problems(rows),
        "languages": {"spanish": spanish, "english": len(rows) - spanish},
    }


def _busiest_days(rows: list[dict]) -> list[dict]:
    days: dict[str, list[dict]] = {}
    for row in rows:
        if set(row["topics"].split(",")) & set(WEATHER_TOPICS):
            days.setdefault(row["published_at"][:10], []).append(row)
    ranked = sorted(days.items(), key=lambda item: (-len(item[1]), item[0]))[:BUSIEST_DAYS]
    return [{"date": day, "stories": len(stories), "outlets": len({s["publisher"] for s in stories}),
             "headline": stories[0]["headline"], "source_url": stories[0]["source_url"]} for day, stories in ranked]


def _coverage(db: Database, since: str, until: str) -> list[dict]:
    """Each county's stories (those that name it; Valley-wide ones belong to no county) beside its claims and NWS reports."""
    result = []
    for slug in sorted(COUNTIES):
        names, parameters = _news_in(slug, valley_wide=False)
        stories = db.scalar(
            f"select count(*) from news_articles where {names} and published_at >= :since and published_at <= :until",
            parameters | {"since": since, "until": until + "T99"},
        ) or 0
        claims = _count_by(db, "select 'all' as key, count(*) as n from nfip_claims where county = ? and date_of_loss >= ?"
                               " and date_of_loss <= ?", (slug, since, until)).get("all", 0)
        nws = _count_by(db, "select 'all' as key, count(*) as n from nws_flood_reports where county = ? and reported_at >= ?"
                            " and reported_at <= ?", (slug, since, until + "T99")).get("all", 0)
        result.append({
            "county": slug, "stories": stories, "claims": claims, "nws_reports": nws,
            "stories_per_100_claims": round(100 * stories / claims, 1) if claims else None,
            "stories_per_nws_report": round(stories / nws, 1) if nws else None,
        })
    return result


def _recurring_places(rows: list[dict]) -> list[dict]:
    """Streets and waterways named in two or more stories ("The Military Highway" is Military Highway)."""
    found: dict[str, dict] = {}
    for row in rows:
        names = {name.strip().removeprefix("The ").strip() for name in (row["places"] or "").split(";") if name.strip()}
        for name in names:
            if name.lower() in VAGUE_PLACES:
                continue
            place = found.setdefault(name.lower(), {"name": name, "ids": set(), "first": row["published_at"][:10]})
            place["ids"].add(row["id"])
            place |= {"last": row["published_at"][:10], "latest_headline": row["headline"], "latest_url": row["source_url"]}
    ranked = sorted((p for p in found.values() if len(p["ids"]) >= 2), key=lambda p: (-len(p["ids"]), p["name"]))
    return [{"name": p["name"], "stories": len(p["ids"]), "first": p["first"], "last": p["last"],
             "latest_headline": p["latest_headline"], "latest_url": p["latest_url"]} for p in ranked[:TOP_PLACES]]


def _water_problems(rows: list[dict]) -> list[dict]:
    """Towns with stories about a problem with their water service (boil-water notices, outages, low pressure, broken
    mains, sewage, restrictions), most first."""
    towns: dict[str, dict] = {}
    for row in rows:
        terms = {term.strip().replace("-", " ") for term in row["matched_terms"].split(",")}
        if not row["city"] or not terms & WATER_PROBLEM_TERMS:
            continue
        town = towns.setdefault(row["city"], {"city": row["city"], "county": row["county"], "stories": 0,
                                              "first": row["published_at"][:10]})
        town["stories"] += 1
        town |= {"last": row["published_at"][:10], "latest_headline": row["headline"], "latest_url": row["source_url"]}
    return sorted(towns.values(), key=lambda t: (-t["stories"], t["city"]))[:TOP_WATER_TOWNS]


def news_timeline(db: Database, start: date, end: date, county_slug: str | None = None) -> list[dict]:
    """Every day from `start` to `end` with the stories published that day, oldest first."""
    where, parameters = _news_in(county_slug)
    stories = _news_rows(
        db,
        f"""select {NEWS_COLUMNS} from news_articles where {where}
            and substr(published_at, 1, 10) between :start and :end order by published_at, id""",
        parameters | {"start": start.isoformat(), "end": end.isoformat()},
    )
    by_day: dict[str, list[dict]] = {}
    for story in stories:
        by_day.setdefault(story["published_at"][:10], []).append(story)
    days = [(start + timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]
    return [{"date": day, "stories": by_day.get(day, [])} for day in days]


# ---- finding stories ----

NEWS_TOPICS = ("flood", "rain", "storm", "drought", "water_system", "water")


@dataclass(frozen=True)
class NewsFilters:
    """What a reader asked for. Values within one filter are alternatives; every filter that is set must hold."""

    q: str = ""  # words, all of which the headline must contain (case and accents ignored)
    year: tuple[int, ...] = ()
    topic: tuple[str, ...] = ()
    kind: tuple[str, ...] = ()
    outlet: tuple[str, ...] = ()
    lang: tuple[str, ...] = ()  # en, es
    excerpt: bool = False  # only stories with a description
    hide_rebuilt: bool = False  # not those whose headline was rebuilt from the web address


def _plain(text: str) -> str:
    """Lower-case text without accents, for searching."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def _language(headline: str) -> str:
    return "es" if headline_is_spanish(headline) else "en"


def _checks(filters: NewsFilters) -> dict:
    """{filter: whether a story passes it}, only for the filters that are set."""
    checks = {}
    if words := _plain(filters.q).split():
        checks["q"] = lambda story: all(word in _plain(story["headline"]) for word in words)
    if filters.year:
        years = {str(year) for year in filters.year}
        checks["year"] = lambda story: story["published_at"][:4] in years
    if filters.topic:
        checks["topic"] = lambda story: any(topic in filters.topic for topic in story["topics"].split(","))
    if filters.kind:
        checks["kind"] = lambda story: story["kind"] in filters.kind
    if filters.outlet:
        checks["outlet"] = lambda story: story["publisher"] in filters.outlet
    if filters.lang:
        checks["lang"] = lambda story: _language(story["headline"]) in filters.lang
    if filters.excerpt:
        checks["excerpt"] = lambda story: bool(story["excerpt"])
    if filters.hide_rebuilt:
        checks["hide_rebuilt"] = lambda story: story["headline_from"] != "address"
    return checks


def _all_news(db: Database) -> list[dict]:
    """Every story, newest first, with the columns filtering and counting need."""
    try:
        return db.app_rows(
            """select id, publisher, source_url, headline, published_at, excerpt, county, counties, city, places,
                      matched_terms, topics, kind, headline_from
               from news_articles order by published_at desc, id"""
        )
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return []


PERIOD_LENGTH = {"month": 7, "year": 4}  # how much of "2020-07-27" names the period


def news_explore(db: Database, filters: NewsFilters, limit: int, offset: int, group: str | None = None, period: str = "") -> dict:
    """One page of the stories that pass every filter, and how many stories each option would show with the other
    filters kept, how many each month has, and, for each filter that is set, how many there would be without it.
    With a `group` (month or year) the page is of one `period` only: the one asked for, or the newest that has
    stories. The counts are always over the whole archive, whatever the period."""
    checks = _checks(filters)
    stories = _all_news(db)
    matching: list[dict] = []
    months: Counter[str] = Counter()
    without: Counter[str] = Counter()
    count: dict[str, Counter[str]] = {group: Counter() for group in ("year", "topic", "kind", "outlet", "lang", "show")}
    for story in stories:
        failed = {name for name, passes in checks.items() if not passes(story)}
        if not failed:
            matching.append(story)
            months[story["published_at"][:7]] += 1
        if len(failed) > 1:
            continue
        only = next(iter(failed), None)  # the one filter it fails, if any
        for name in checks:
            without[name] += only in (None, name)
        if only in (None, "year"):
            count["year"][story["published_at"][:4]] += 1
        if only in (None, "topic"):
            count["topic"].update(topic for topic in story["topics"].split(",") if topic)
        if only in (None, "kind"):
            count["kind"][story["kind"]] += 1
        if only in (None, "outlet"):
            count["outlet"][story["publisher"]] += 1
        if only in (None, "lang"):
            count["lang"][_language(story["headline"])] += 1
        if only in (None, "excerpt"):
            count["show"]["excerpt"] += bool(story["excerpt"])
        if only in (None, "hide_rebuilt"):
            count["show"]["hide_rebuilt"] += story["headline_from"] != "address"

    archive_outlets = Counter(story["publisher"] for story in stories)
    values = {
        "year": sorted({story["published_at"][:4] for story in stories}, reverse=True),
        "topic": NEWS_TOPICS,
        "kind": ("news", "official"),
        "outlet": sorted(archive_outlets, key=lambda name: (-count["outlet"][name], -archive_outlets[name], name)),
        "lang": ("en", "es"),
        "show": ("excerpt", "hide_rebuilt"),
    }
    in_period = matching
    shown_period = None
    if group and matching:
        length = PERIOD_LENGTH[group]
        in_period = [story for story in matching if story["published_at"][:length] == period]
        shown_period = period if in_period else matching[0]["published_at"][:length]  # else the newest
        in_period = in_period or [story for story in matching if story["published_at"][:length] == shown_period]
    page = [story["id"] for story in in_period[offset:offset + limit]]
    shown = _news_rows(
        db, f"select {NEWS_COLUMNS} from news_articles where id in ({','.join('?' * len(page))}) order by published_at desc, id",
        tuple(page),
    ) if page else []
    return {
        "total": len(matching),
        "period": shown_period,
        "period_total": len(in_period),
        "stories": shown,
        "months": [{"month": month, "stories": n} for month, n in sorted(months.items())],
        "options": {name: [{"value": v, "count": count[name][v]} for v in listed] for name, listed in values.items()},
        "without": {name: without[name] for name in checks},
    }


def _coverage_of(db: Database, stories: list[dict], years: tuple[int, ...], through: date) -> list[dict]:
    """Each county's stories among `stories` (those that name it; Valley-wide ones belong to no county) beside its claims
    and NWS reports in the same `years`, or from NEWS_ANALYSIS_FIRST_YEAR to `through` when no year was picked."""
    if years:
        in_span, span = f"substr({{day}}, 1, 4) in ({','.join('?' * len(years))})", tuple(str(year) for year in years)
        counted = stories
    else:
        in_span, span = "substr({day}, 1, 10) between ? and ?", (f"{NEWS_ANALYSIS_FIRST_YEAR}-01-01", through.isoformat())
        counted = [story for story in stories if span[0] <= story["published_at"][:10] <= span[1]]
    named = Counter(slug for story in counted for slug in {story["county"], *story["counties"].split(",")} if slug)
    claims = _count_by(db, f"select county as key, count(*) as n from nfip_claims where {in_span.format(day='date_of_loss')} group by county", span)
    nws = _count_by(db, f"select county as key, count(*) as n from nws_flood_reports where {in_span.format(day='reported_at')} group by county", span)
    rows = [{
        "county": slug, "stories": named[slug], "claims": claims.get(slug, 0), "nws_reports": nws.get(slug, 0),
        "stories_per_100_claims": round(100 * named[slug] / claims[slug], 1) if claims.get(slug) else None,
        "stories_per_nws_report": round(named[slug] / nws[slug], 1) if nws.get(slug) else None,
    } for slug in sorted(COUNTIES)]
    return sorted(rows, key=lambda row: (-row["stories"], row["county"]))


def news_patterns(db: Database, filters: NewsFilters, through: date) -> dict:
    """The places named again and again, the water-service problems and each county's coverage in the stories that pass
    every filter. Claims and NWS reports can follow only the years."""
    checks = _checks(filters).values()
    stories = [story for story in reversed(_all_news(db)) if all(passes(story) for passes in checks)]
    return {
        "places": _recurring_places(stories),
        "water_systems": _water_problems(stories),
        "coverage": _coverage_of(db, stories, filters.year, through),
        "coverage_since": None if filters.year else NEWS_ANALYSIS_FIRST_YEAR,
    }
