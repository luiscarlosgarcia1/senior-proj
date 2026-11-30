"""Browser tests: the real app, served by Uvicorn on a free port, in Chromium.

The fixture database gets real map data where the browser needs it: county
outlines, a FEMA hazard polygon, and genuine vector tiles for the tiled TWDB
layer. Basemaps point at the app's offline style, so no test needs the network.
"""

from __future__ import annotations

import contextlib
import gzip
import json
import socket
import threading
import time

import pytest
import uvicorn
from browser_support import wait_js
from database import open_database, replace_table
from fixture_db import LAYERS, SUSCEPTIBILITY_GEOJSON, _layer, build_fixture_database

pytest.importorskip("pyogrio", reason="tiles need the pipeline dependency group")

import layer_tiles

from rgv_flood import assets, vendor
from rgv_flood.app import create_app
from rgv_flood.settings import Settings

OFFLINE = "/static/basemap/offline.json"
COUNTY_BOXES = {
    "Cameron": (-97.86, 25.84, -97.15, 26.40),
    "Hidalgo": (-98.59, 26.05, -97.86, 26.78),
    "Starr": (-99.17, 26.20, -98.59, 26.78),
    "Willacy": (-97.95, 26.33, -97.30, 26.60),
}


def _box(west, south, east, north):
    return {"type": "Polygon", "coordinates": [[[west, south], [east, south], [east, north], [west, north], [west, south]]]}


def _collection(features):
    return json.dumps({"type": "FeatureCollection", "features": features})


COUNTIES = _collection([
    {"type": "Feature", "properties": {"county": name}, "geometry": _box(*box)} for name, box in COUNTY_BOXES.items()
])
HAZARD = _collection([{
    "type": "Feature", "geometry": _box(-98.3, 26.1, -98.1, 26.3),
    "properties": {"source": "FEMA NFHL", "original_category": "AE", "relative_class": "high", "county": "Hidalgo"},
}])
TWDB_SQUARE = _collection([{
    "type": "Feature", "geometry": _box(-98.25, 26.15, -98.15, 26.25),
    "properties": {"source": "TWDB", "original_category": "1% annual chance", "relative_class": "high"},
}])


# A 1x1 GIF: photo URLs stay on the page (no network) and the CSP allows data: images.
PIXEL = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"


def _point(lng, lat, **properties):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lng, lat]}, "properties": properties}


RAYMONDVILLE = (-97.78, 26.48)
FEMA_PHOTOS = _collection([_point(*RAYMONDVILLE, overlay_type="fema_photos", town="Raymondville", county="Willacy", photos=[
    {"taken": f"2008-07-2{n}", "caption": f"Raymondville, TX -- Flooded street number {n}.", "credit": "Jacinta Quesada",
     "thumb_url": PIXEL, "page_url": f"https://commons.wikimedia.org/wiki/File:{n}.jpg"}
    for n in range(1, 6)
])])
HIDALGO_PHOTOS = _collection([
    _point(-98.2, 26.2, overlay_type="flood_photo", event="June 2019", taken="2019-06-27 09:54", photo_url=PIXEL),
    _point(-98.1, 26.3, overlay_type="flood_photo", event="June 2018", taken="2018-06-21 17:56"),
])
INFRASTRUCTURE = _collection([
    _point(-98.4, 26.1, overlay_type="flood_infrastructure", kind="dam", name="Retamal Diversion Dam",
           source="Overture Maps Foundation", county="Hidalgo"),
    _point(-98.0, 26.45, overlay_type="flood_infrastructure", kind="dam", name="<b>x</b>", county="Hidalgo"),
])


def browser_layers() -> list[dict]:
    by_id = {row["id"]: dict(row) for row in LAYERS}
    by_id["county-boundaries"]["geojson_gzip"] = gzip.compress(COUNTIES.encode())
    by_id["fema-nfhl"]["geojson_gzip"] = gzip.compress(HAZARD.encode())
    by_id["twdb-cursory-1in100"]["geojson_gzip"] = gzip.compress(TWDB_SQUARE.encode())
    susceptibility = by_id["hidalgo-susceptibility-v1"]
    susceptibility["delivery"] = "tiles"
    susceptibility["tiles_hash"] = "fixture-susceptibility-tiles"
    susceptibility["geojson_gzip"] = gzip.compress(SUSCEPTIBILITY_GEOJSON.encode())
    by_id["hcdd1-flood-photos"]["geojson_gzip"] = gzip.compress(HIDALGO_PHOTOS.encode())
    extra = [
        _layer("fema-flood-photos", FEMA_PHOTOS, position=7, layer_group="evidence", feature_count=1,
               row_label="Flood photos, FEMA", short_label="Flood photos, FEMA", legend_json='{"shape": "fema", "color": "fema"}'),
        _layer("flood-infrastructure", INFRASTRUCTURE, position=8, layer_group="works", feature_count=2,
               row_label="Flood infrastructure, state flood plan", short_label="Flood infrastructure, state flood plan",
               legend_json='{"shape": "diaf", "color": "infra"}'),
    ]
    return [*by_id.values(), *extra]


@pytest.fixture(scope="session")
def browser_db(tmp_path_factory):
    folder = tmp_path_factory.mktemp("browser")
    database = build_fixture_database(folder / "rgv-flood.sqlite3", history=True)
    tiles = layer_tiles.cut_tiles("twdb-cursory-1in100", TWDB_SQUARE, folder)
    susceptibility_tiles = layer_tiles.cut_tiles("hidalgo-susceptibility-v1", SUSCEPTIBILITY_GEOJSON, folder)
    with open_database(database) as connection:
        replace_table(connection, "layers", browser_layers())
        replace_table(connection, "layer_tiles", [
            *({"layer_id": "twdb-cursory-1in100", "z": z, "x": x, "y": y, "data": data} for z, x, y, data in tiles),
            *({"layer_id": "hidalgo-susceptibility-v1", "z": z, "x": x, "y": y, "data": data}
              for z, x, y, data in susceptibility_tiles),
        ])
    return database


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextlib.contextmanager
def serving(database, **settings):
    """The real app on a free port, for the duration of the block: yields (its address, the app)."""
    vendor.fetch_all()
    assets.build_css(minify=False)
    app = create_app(Settings(
        database=database, live_signals_scheduler_enabled=False,
        basemap_light_style=OFFLINE, basemap_dark_style=OFFLINE, **settings,
    ))
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}", app
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture(scope="session")
def live_server(browser_db):
    with serving(browser_db) as (address, _app):
        yield address


class NoModel:
    """Stands in for the chatbot's model in browser tests: it must never be asked anything."""

    def complete(self, messages, tools):
        raise AssertionError("a browser test reached the model; stub /api/v1/chat with page.route instead")


@pytest.fixture(scope="session")
def chat_server(browser_db, tmp_path_factory):
    """The app with the chat box switched on. The settings are made-up values that only turn the feature on;
    the model is replaced so nothing here can ever call Azure."""
    with serving(
        browser_db, chat_usage_database=tmp_path_factory.mktemp("chat") / "usage.sqlite3",
        azure_openai_endpoint="https://azure.invalid", azure_openai_api_key="not-a-real-key",
        azure_openai_deployment="none", session_secret="x" * 40,
    ) as (address, app):
        app.state.chat.model = NoModel()
        yield address


@pytest.fixture()
def console_errors(page):
    """Every console error and uncaught page error; tests assert it stays empty."""
    errors: list[str] = []
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.on("pageerror", lambda error: errors.append(str(error)))
    return errors


@pytest.fixture()
def map_page(page, live_server, console_errors):
    """The map page, loaded, with the map ready (window.__rgvMap exposed by ?test=1)."""

    def open_(hash_: str = ""):
        page.goto(f"{live_server}/map?test=1{hash_}")
        wait_js(page, "window.__rgvMap && window.__rgvMap.isStyleLoaded()")
        return page

    return open_

