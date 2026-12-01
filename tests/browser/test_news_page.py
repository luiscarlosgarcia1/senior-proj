"""Water in the news: find stories with filters that live in the address, on a wide screen and on a phone."""

import re
import sqlite3
from contextlib import closing

import pytest
from browser_support import wait_js
from playwright.sync_api import expect


def _open(page, live_server, query=""):
    page.goto(f"{live_server}/news{query}")
    wait_js(page, "document.querySelector('[data-chips]:not([x-cloak])') && document.querySelector('#panel-stories:not([aria-busy])')")
    return page


def _rail(page, label):
    return page.locator("[data-rail] label", has_text=label).locator("input")


@pytest.fixture()
def archive(browser_db):
    """Write to the browser database, and put the news tables back afterwards."""
    tables = ("news_articles", "news_article_copies")
    with closing(sqlite3.connect(browser_db)) as connection, connection:
        for table in tables:
            connection.execute(f"create table keep_{table} as select * from {table}")

    def write(sql, *parameters):
        with closing(sqlite3.connect(browser_db)) as connection, connection:
            return connection.execute(sql, parameters).fetchall()

    yield write
    with closing(sqlite3.connect(browser_db)) as connection, connection:
        for table in tables:
            connection.execute(f"delete from {table}")
            connection.execute(f"insert into {table} select * from keep_{table}")
            connection.execute(f"drop table keep_{table}")


def test_a_first_visit_starts_at_the_newest_year(page, live_server, console_errors):
    _open(page, live_server)

    expect(page).to_have_url(f"{live_server}/news?year=2020")
    expect(page.locator("[data-story]")).to_have_count(2)
    expect(page.locator("[data-shown]")).to_have_text("1–2 of 2")
    expect(page.locator("[data-chips]")).not_to_be_visible()  # the rail shows what is picked
    expect(_rail(page, "2020")).to_be_checked()
    wait_js(page, "document.querySelector('[data-bars].js-plotly-plot')?.data[0].x.length === 12")
    assert console_errors == []


def test_filters_narrow_the_list_and_back_steps_through_them(page, live_server):
    _open(page, live_server, "?year=2020")
    expect(page.locator("[data-story]")).to_have_count(2)

    _rail(page, "Storm").check()
    expect(page.locator("[data-story]")).to_have_count(1)
    expect(page).to_have_url(f"{live_server}/news?year=2020&topic=storm")
    _rail(page, "Flood").check()
    expect(page.locator("[data-story]")).to_have_count(2)  # alternatives within a filter

    page.go_back()
    expect(page.locator("[data-story]")).to_have_count(1)
    expect(_rail(page, "Flood")).not_to_be_checked()


def test_on_a_phone_a_chip_removes_its_filter(page, live_server):
    page.set_viewport_size({"width": 375, "height": 812})
    _open(page, live_server, "?topic=rain&kind=official")

    page.locator("[data-chips] button", has_text="Rain").click()
    expect(page).to_have_url(f"{live_server}/news?kind=official")


def test_clear_all_removes_every_filter(page, live_server):
    _open(page, live_server, "?kind=news")
    page.locator("[data-clear-all]").click()
    expect(page.locator("[data-periods] button")).to_have_count(3)  # all years, and the two with stories
    expect(page.locator("[data-clear-all]")).not_to_be_visible()


def test_search_waits_for_a_pause_and_adds_one_step_to_back(page, live_server):
    _open(page, live_server, "?tab=stories")

    page.locator("[data-search]").press_sequentially("weslaco", delay=20)
    expect(page.locator("[data-story]")).to_have_count(1)
    expect(page).to_have_url(f"{live_server}/news?q=weslaco")
    page.go_back()
    expect(page.locator("[data-story]")).to_have_count(3)
    expect(page.locator("[data-search]")).to_have_value("")


def test_each_period_is_a_tab_and_back_returns_to_the_last_one(page, live_server):
    _open(page, live_server, "?tab=stories")
    tabs = page.locator("[data-periods] button")
    expect(tabs).to_have_text(["All years", "2020 2", "2018 1"])
    expect(tabs.nth(0)).to_have_attribute("aria-selected", "true")
    expect(page.locator("[data-story]")).to_have_count(3)  # everything, until a period is picked

    tabs.nth(2).click()
    expect(page.locator("[data-story]")).to_have_count(1)
    expect(tabs.nth(2)).to_have_attribute("aria-selected", "true")
    expect(page).to_have_url(f"{live_server}/news?tab=stories&period=2018")
    page.go_back()
    expect(page.locator("[data-story]")).to_have_count(3)

    tabs.nth(0).focus()
    page.keyboard.press("ArrowRight")
    expect(page.locator("[data-story]")).to_have_count(2)
    page.keyboard.press("ArrowLeft")  # and back round to all of them
    expect(page.locator("[data-story]")).to_have_count(3)
    expect(page).to_have_url(f"{live_server}/news?tab=stories")


def test_clicking_a_bar_opens_its_tab(page, live_server):
    _open(page, live_server, "?tab=stories")
    wait_js(page, "document.querySelector('[data-bars] .bars .point')")

    page.evaluate("document.querySelector('[data-bars]').emit('plotly_click', {points: [{x: '2018'}]})")

    expect(page).to_have_url(f"{live_server}/news?tab=stories&period=2018")
    expect(page.locator("[data-story]")).to_have_count(1)


def test_one_year_starts_at_all_months_with_the_months_in_calendar_order(page, live_server, archive):
    columns = [row[1] for row in archive("pragma table_info(news_articles)")]
    february = {"id": "'february'", "source_url": "'https://more.test/february'", "published_at": "'2020-02-10T12:00:00Z'"}
    archive(f"insert into news_articles select {', '.join(february.get(c, c) for c in columns)} from news_articles where id = 'news-1'")
    _open(page, live_server, "?year=2020")
    tabs = page.locator("[data-periods] button")

    # month names only: a count beside one reads as a date
    expect(tabs).to_have_text(["All months", "Feb", "Jul"])
    expect(tabs.nth(0)).to_have_attribute("aria-selected", "true")
    expect(page.locator("[data-story]")).to_have_count(3)
    # no month is picked, so no bar is faded
    wait_js(page, "document.querySelector('[data-bars].js-plotly-plot')?.data[0].marker.opacity.every((o) => o === 1)")

    tabs.nth(1).click()
    expect(page.locator("[data-story]")).to_have_count(1)
    expect(page).to_have_url(f"{live_server}/news?year=2020&period=2020-02")
    tabs.nth(0).click()
    expect(page.locator("[data-story]")).to_have_count(3)
    expect(page).to_have_url(f"{live_server}/news?year=2020")


def test_nothing_matching_names_the_filters_and_offers_a_way_out(page, live_server):
    _open(page, live_server, "?kind=news&topic=drought")

    empty = page.locator("[data-empty]")
    expect(empty).to_contain_text("Drought and supply, News")
    empty.locator("[data-suggestion]").click()
    expect(page.locator("[data-story]").first).to_be_visible()


def test_a_failure_keeps_the_filters_and_retries(page, live_server):
    page.route("**/api/v1/news/explore*", lambda route: route.fulfill(status=500))
    page.goto(f"{live_server}/news?topic=storm")
    expect(page.locator("[data-failed]")).to_be_visible()

    page.unroute("**/api/v1/news/explore*")
    page.locator("[data-failed] button").click()
    expect(page.locator("[data-story]")).to_have_count(1)


def test_a_rebuilt_headline_is_labeled_and_other_outlets_are_linked(page, live_server, archive):
    archive("update news_articles set headline_from = 'address' where id = 'news-1'")
    archive("insert into news_article_copies select *, 'news-1', 'same_story' from news_articles where id = 'news-3'")
    _open(page, live_server, "?tab=stories")

    expect(page.locator("[data-from-address]:visible")).to_have_count(1)
    expect(page.locator("[data-also-reported]:visible a")).to_have_attribute("href", "https://example.test/news/news-3")


def test_a_long_period_is_read_a_page_at_a_time(page, live_server, archive):
    columns = [row[1] for row in archive("pragma table_info(news_articles)")]
    for n in range(40):
        picked = ", ".join(f"'more-{n}'" if c == "id" else f"'https://more.test/{n}'" if c == "source_url" else c for c in columns)
        archive(f"insert into news_articles select {picked} from news_articles where id = 'news-2'")
    _open(page, live_server, "?tab=stories&period=2018")

    expect(page.locator("[data-story]")).to_have_count(25)
    expect(page.locator("[data-previous]")).to_be_disabled()
    page.locator("[data-next]").click()
    expect(page.locator("[data-shown]")).to_have_text("26–41 of 41")
    expect(page.locator("[data-story]")).to_have_count(16)
    expect(page.locator("[data-next]")).to_be_disabled()


def test_the_tabs_work_with_the_keyboard_and_coverage_follows_the_filters(page, live_server, console_errors):
    _open(page, live_server, "?year=2018")

    page.locator("#tab-stories").focus()
    page.keyboard.press("ArrowLeft")
    expect(page.locator("#tab-coverage")).to_be_focused()
    expect(page).to_have_url(re.compile(r"tab=coverage"))
    expect(page.locator("#panel-coverage [data-row]")).to_have_count(4)
    hidalgo = page.locator("#panel-coverage [data-row]", has_text="Hidalgo").locator("td")
    expect(hidalgo.nth(1)).to_have_text("1")  # its stories, claims and reports of 2018
    expect(page.locator("#panel-coverage h2")).to_have_text("Coverage by county")
    page.locator("[data-clear-all]").click()
    expect(hidalgo.nth(1)).to_have_text("2")
    expect(page.locator("#panel-coverage h2")).to_have_text("Coverage by county, 2017 on")
    page.locator("#tab-places").click()
    expect(page.locator("#panel-places")).to_be_visible()
    assert console_errors == []


def test_on_a_phone_the_sheet_changes_nothing_until_show(page, live_server):
    page.set_viewport_size({"width": 375, "height": 812})
    _open(page, live_server, "?tab=stories")
    expect(page.locator("[data-rail]")).not_to_be_visible()

    page.locator("[data-open-filters]").click()
    sheet = page.locator("[data-sheet]")
    sheet.locator("label", has_text="Storm").click()
    expect(sheet.locator("[data-apply]")).to_have_text("Show 1 stories")
    page.keyboard.press("Escape")  # discards
    expect(page.locator("[data-story]")).to_have_count(3)

    page.locator("[data-open-filters]").click()
    expect(sheet.locator("label", has_text="Storm").locator("input")).not_to_be_checked()
    sheet.locator("label", has_text="Storm").click()
    sheet.locator("[data-apply]").click()
    expect(page.locator("[data-story]")).to_have_count(1)
    expect(page.locator("[data-open-filters]")).to_have_text("Filters · 1")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_every_page_links_to_the_news_page(page, live_server):
    page.goto(f"{live_server}/trends")

    page.locator("header a[href='/news']").click()

    expect(page).to_have_url(re.compile(r"/news"))
