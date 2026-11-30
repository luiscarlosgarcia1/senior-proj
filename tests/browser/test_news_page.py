"""Water in the news: a source-first archive of publisher coverage."""

import re
import sqlite3
from contextlib import closing

from browser_support import wait_js
from playwright.sync_api import expect


def _open(page, live_server):
    page.goto(f"{live_server}/news")
    wait_js(page, "document.querySelectorAll('[data-outlet]').length > 0")
    return page


def test_news_page_groups_the_archive_by_publisher(page, live_server, console_errors):
    _open(page, live_server)

    expect(page.locator("[data-outlet-directory] [data-outlet]")).to_have_count(1)
    expect(page.locator("[data-outlet-directory] [data-outlet] span").first).to_have_text("C5")
    expect(page.locator("[data-outlet-archive]")).to_contain_text("KRGV Channel 5 News")
    expect(page.locator("[data-source-stories] a")).to_have_count(3)
    expect(page.locator("[data-published-timeline]")).to_be_visible()
    expect(page.locator("[data-outlet-profile]")).to_contain_text("3 linked water-related stories")
    expect(page.locator("[data-notable-places]")).to_contain_text("Weslaco")
    assert console_errors == []


def test_topic_filter_narrows_the_selected_publishers_archive(page, live_server):
    _open(page, live_server)

    topic = page.get_by_role("button", name="Rain")
    topic.click()

    expect(topic).to_have_class(re.compile(r".*\bbg-brand\b.*"))
    expect(page.locator("[data-source-stories] a")).to_have_count(1)
    expect(page.locator("[data-source-stories]")).to_contain_text("Hidalgo County drainage crews")


def test_the_county_narrows_the_page(page, live_server):
    _open(page, live_server)

    page.locator("#county-news").select_option("cameron")

    expect(page.locator("[data-outlet-profile]")).to_contain_text("1 linked water-related stories")


def test_every_page_links_to_the_news_page(page, live_server):
    page.goto(f"{live_server}/trends")

    page.locator("header a[href='/news']").click()

    expect(page).to_have_url(f"{live_server}/news")


def test_a_headline_rebuilt_from_the_web_address_says_so_and_other_outlets_are_linked(page, live_server, browser_db):
    with closing(sqlite3.connect(browser_db)) as connection, connection:
        connection.execute("update news_articles set headline_from = 'address' where id = 'news-1'")
        row = connection.execute("select * from news_articles where id = 'news-1'")
        story = dict(zip([d[0] for d in row.description], row.fetchone(), strict=True)) | {
            "id": "copy-1", "publisher": "Border Report (Nexstar)", "source_url": "https://br.test/a", "article_id": "news-1", "reason": "same_story"}
        connection.execute(f"insert or replace into news_article_copies ({', '.join(story)}) values ({', '.join('?' * len(story))})", tuple(story.values()))
    try:
        _open(page, live_server)
        expect(page.locator("[data-source-stories] [data-from-address]:visible")).to_have_count(1)
        expect(page.locator("[data-source-stories] [data-also-reported]:visible")).to_contain_text("Border Report (Nexstar)")
    finally:
        with closing(sqlite3.connect(browser_db)) as connection, connection:
            connection.execute("update news_articles set headline_from = 'page' where id = 'news-1'")
            connection.execute("delete from news_article_copies where id = 'copy-1'")


def test_show_more_reads_on_through_the_archive(page, live_server, browser_db):
    with closing(sqlite3.connect(browser_db)) as connection, connection:
        row = connection.execute("select * from news_articles where id = 'news-2'")
        model = dict(zip([d[0] for d in row.description], row.fetchone(), strict=True))
        for n in range(60):
            story = model | {"id": f"more-{n}", "source_url": f"https://more.test/{n}"}
            connection.execute(f"insert into news_articles ({', '.join(story)}) values ({', '.join('?' * len(story))})", tuple(story.values()))
    try:
        _open(page, live_server)
        stories = page.locator("[data-source-stories] li[data-story]")
        expect(stories).to_have_count(50)
        page.locator("[data-show-more]").click()
        expect(stories).to_have_count(63)
        expect(page.locator("[data-show-more]")).not_to_be_visible()
    finally:
        with closing(sqlite3.connect(browser_db)) as connection, connection:
            connection.execute("delete from news_articles where id like 'more-%'")
