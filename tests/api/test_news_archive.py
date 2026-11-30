"""API: reading the news list (/api/v1/news) one publisher and one page at a time."""

import sqlite3
from contextlib import closing

import pytest


def add_stories(path, count, publisher="Big Outlet"):
    with closing(sqlite3.connect(path)) as connection, connection:
        columns = [row[1] for row in connection.execute("pragma table_info(news_articles)")]
        model = dict(zip(columns, connection.execute("select * from news_articles where id = 'news-1'").fetchone(), strict=True))
        for n in range(count):
            story = model | {"id": f"big-{n:04d}", "publisher": publisher, "source_url": f"https://big.test/{n}",
                             "published_at": f"2019-01-01T{n // 60:02d}:{n % 60:02d}:00Z"}
            connection.execute(f"insert into news_articles ({', '.join(story)}) values ({', '.join('?' * len(story))})", tuple(story.values()))


def test_one_publishers_stories(api_client, fixture_db):
    add_stories(fixture_db, 2)

    stories = api_client.get("/api/v1/news", params={"publisher": "Big Outlet"}).json()

    assert [s["id"] for s in stories] == ["big-0001", "big-0000"]


def test_pages_cover_the_whole_archive_once_each(api_client, fixture_db):
    add_stories(fixture_db, 250)
    seen = []
    for _ in range(10):  # bounded: a server that ignores `offset` must fail, not hang
        page = api_client.get("/api/v1/news", params={"publisher": "Big Outlet", "limit": 100, "offset": len(seen)}).json()
        if not page:
            break
        seen += [s["id"] for s in page]

    assert len(seen) == len(set(seen)) == 250


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 201}, {"offset": -1}])
def test_a_bad_page_is_a_422(api_client, params):
    assert api_client.get("/api/v1/news", params=params).status_code == 422
