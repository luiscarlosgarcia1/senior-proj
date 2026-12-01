"""Phones, upright and sideways: every page has the same top navigation; only the map has a bottom bar, for its own views."""

import pytest
from browser_support import wait_js
from playwright.sync_api import expect

PAGES = ["/", "/map", "/news", "/claims", "/trends"]
UPRIGHT, SIDEWAYS = {"width": 375, "height": 812}, {"width": 812, "height": 375}


@pytest.mark.parametrize("size", [UPRIGHT, SIDEWAYS], ids=["upright", "sideways"])
@pytest.mark.parametrize("path", PAGES)
def test_every_page_has_the_same_top_navigation_and_fits(page, live_server, path, size):
    page.set_viewport_size(size)
    page.goto(f"{live_server}{path}")
    links = page.locator("body header").first.locator("nav a")

    expect(links).to_have_text(["Map", "News", "Claims", "Trends"], use_inner_text=True)
    for link in links.all():
        box = link.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= size["width"], link.inner_text()
    # one line for the title and one for the links at most
    assert page.locator("body header").first.locator("> div").first.bounding_box()["height"] <= 100
    assert page.evaluate("document.documentElement.scrollWidth") <= size["width"]
    # the page reaches under a notch instead of leaving bars beside it
    assert "viewport-fit=cover" in page.locator('meta[name="viewport"]').get_attribute("content")
    expect(page.locator("nav[data-bottom-nav]")).to_have_count(1 if path == "/map" else 0)


def _open_map(page, live_server, size):
    page.set_viewport_size(size)
    page.goto(f"{live_server}/map?test=1")
    wait_js(page, "window.__rgvMap && window.__rgvMap.isStyleLoaded()")


def test_the_bottom_bar_only_switches_the_maps_views(page, live_server):
    _open_map(page, live_server, UPRIGHT)
    bar = page.locator("nav[data-bottom-nav]")

    expect(bar.locator("button")).to_have_count(3)
    expect(bar.locator("a")).to_have_count(0)


def test_a_sideways_phone_keeps_a_usable_map_beside_the_filters(page, live_server):
    _open_map(page, live_server, SIDEWAYS)
    the_map, layers = page.locator('main[data-view="map"]'), page.locator('aside[data-view="layers"]')
    assert the_map.bounding_box()["height"] >= 220

    page.get_by_role("button", name="Filters").click()

    expect(layers).to_be_visible()
    expect(the_map).to_be_visible()  # the change a filter makes is seen as it is made
    assert layers.bounding_box()["width"] <= 320
    assert layers.locator("[data-row]").nth(2).bounding_box()["y"] < SIDEWAYS["height"] - 46  # at least three rows show above the bar
    wait_js(page, "window.__rgvMap.getCanvas().clientWidth > 400")


TABLETS = {"mini upright": (744, 1133), "upright": (820, 1180), "sideways": (1180, 820), "small sideways": (1024, 768)}


@pytest.mark.parametrize("width, height", TABLETS.values(), ids=TABLETS)
def test_a_tablet_gets_the_desktop_map_with_layers_on_the_left(page, live_server, width, height):
    _open_map(page, live_server, {"width": width, "height": height})
    the_map, layers = page.locator('main[data-view="map"]'), page.locator('aside[data-view="layers"]')

    expect(layers).to_be_visible()
    expect(the_map).to_be_visible()
    assert layers.bounding_box()["x"] == 0 and the_map.bounding_box()["x"] >= layers.bounding_box()["width"] - 1
    assert the_map.bounding_box()["width"] >= 400
    for hidden in ("nav[data-bottom-nav]", "[data-open-filters]", "[data-close-filters]"):
        expect(page.locator(hidden)).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth") <= width

    # with no bottom bar, the live alerts open from the header, as on a desktop
    page.locator("header button[aria-controls=live-alert-panel]").click()
    expect(page.locator("#live-alert-panel")).to_be_visible()
