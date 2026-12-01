"""Map page on a phone: the layer filters are reachable from the map itself, and the page fits the screen."""

from browser_support import wait_js
from playwright.sync_api import expect


def _open(page, live_server, width=375, height=812):
    page.set_viewport_size({"width": width, "height": height})
    page.goto(f"{live_server}/map?test=1")
    wait_js(page, "window.__rgvMap && window.__rgvMap.isStyleLoaded()")


def test_filters_open_from_the_map_and_close_again(page, live_server):
    _open(page, live_server)
    layers, the_map = page.locator('aside[data-view="layers"]'), page.locator('main[data-view="map"]')

    page.get_by_role("button", name="Filters").click()
    expect(layers).to_be_visible()
    expect(layers.locator("input[type=checkbox]").first).to_be_visible()

    page.get_by_role("button", name="Show map").click()
    expect(the_map).to_be_visible()
    expect(layers).to_be_hidden()
    wait_js(page, "window.__rgvMap.getCanvas().clientWidth > 300")


def test_nothing_is_wider_than_a_small_phone(page, live_server):
    _open(page, live_server, width=360, height=640)

    assert page.evaluate("document.documentElement.scrollWidth") <= 360
    # sized to the visible screen, so a browser's toolbars cannot cover the bottom bar
    assert "h-dvh" in page.locator("body").get_attribute("class")


def test_a_desktop_has_neither_button(page, live_server):
    _open(page, live_server, width=1280, height=800)

    expect(page.locator("[data-open-filters]")).to_be_hidden()
    expect(page.locator("[data-close-filters]")).to_be_hidden()
    expect(page.locator("header nav")).to_be_visible()
