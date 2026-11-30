"""API: the whole news archive, publisher by publisher (/api/v1/news/outlets), and reading it page by page."""

import sqlite3
from contextlib import closing

import pytest


def run(path, sql, *parameters):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(sql, parameters)


def add_stories(path, count, publisher="Big Outlet"):
    with closing(sqlite3.connect(path)) as connection, connection:
        columns = [row[1] for row in connection.execute("pragma table_info(news_articles)")]
        model = dict(zip(columns, connection.execute("select * from news_articles where id = 'news-1'").fetchone(), strict=True))
        for n in range(count):
            story = model | {"id": f"big-{n:04d}", "publisher": publisher, "source_url": f"https://big.test/{n}",
                             "published_at": f"2019-01-01T{n // 60:02d}:{n % 60:02d}:00Z"}
            connection.execute(f"insert into news_articles ({', '.join(story)}) values ({', '.join('?' * len(story))})", tuple(story.values()))


def test_the_directory_counts_every_story_not_just_the_newest_200(api_client, fixture_db):
    add_stories(fixture_db, 250)

    outlets = api_client.get("/api/v1/news/outlets").json()

    assert [(o["publisher"], o["stories"]) for o in outlets] == [("Big Outlet", 250), ("KRGV Channel 5 News", 3)]


def test_an_outlet_has_its_span_topics_and_most_named_towns(api_client):
    (krgv,) = api_client.get("/api/v1/news/outlets").json()

    assert krgv == {
        "publisher": "KRGV Channel 5 News", "stories": 3, "first": "2018-06-21", "last": "2020-07-27", "rebuilt_headlines": 0,
        "topics": {"flood": 2, "rain": 1, "storm": 1, "water_system": 1},
        "towns": [{"name": "Brownsville", "stories": 1}, {"name": "Weslaco", "stories": 1}],
    }


def test_the_directory_counts_headlines_rebuilt_from_the_web_address(api_client, fixture_db):
    run(fixture_db, "update news_articles set headline_from = 'address' where id = 'news-1'")

    assert api_client.get("/api/v1/news/outlets").json()[0]["rebuilt_headlines"] == 1


def test_the_directory_follows_the_county(api_client):
    (krgv,) = api_client.get("/api/v1/news/outlets", params={"county": "cameron"}).json()

    assert krgv["stories"] == 1 and krgv["topics"] == {"flood": 1, "storm": 1}


def test_the_directory_without_a_news_table_is_empty(make_client, fixture_db):
    run(fixture_db, "drop table news_articles")

    assert make_client(fixture_db).get("/api/v1/news/outlets").json() == []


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
