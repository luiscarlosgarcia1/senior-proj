"""API: finding stories (/api/v1/news/explore) and the patterns in them (/api/v1/news/patterns).

Within a filter the values are alternatives (OR); different filters all apply (AND). A count beside an option is how
many stories would match with the other filters kept, over the whole archive.
"""

import sqlite3
from contextlib import closing

import pytest


def run(path, sql, *parameters):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(sql, parameters)


def explore(client, **params):
    response = client.get("/api/v1/news/explore", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def ids(client, **params):
    return [s["id"] for s in explore(client, **params)["stories"]]


def counts(body, group):
    return {o["value"]: o["count"] for o in body["options"][group]}


@pytest.fixture(autouse=True)
def varied_archive(fixture_db):
    """news-1: hidalgo 2020-07 flood · news-2: hidalgo 2018-06 water_system,rain · news-3: cameron 2020-07 flood,storm"""
    run(fixture_db, "update news_articles set publisher = 'ValleyCentral (KVEO, KGBT)', headline_from = 'address', excerpt = null where id = 'news-3'")
    run(fixture_db, "update news_articles set headline = 'Inundación en el condado de Hidalgo tras la lluvia', kind = 'official' where id = 'news-2'")


# ---- filtering ----

def test_without_filters_every_story_newest_first(api_client):
    body = explore(api_client)

    assert body["total"] == 3 and [s["id"] for s in body["stories"]] == ["news-1", "news-3", "news-2"]


@pytest.mark.parametrize("params, expected", [
    ({"year": [2018]}, ["news-2"]),
    ({"year": [2018, 2020]}, ["news-1", "news-3", "news-2"]),
    ({"topic": ["storm", "rain"]}, ["news-3", "news-2"]),
    ({"topic": "flood", "excerpt": "true"}, ["news-1"]),
    ({"kind": "official"}, ["news-2"]),
    ({"outlet": "ValleyCentral (KVEO, KGBT)"}, ["news-3"]),
    ({"outlet": ["ValleyCentral (KVEO, KGBT)", "KRGV Channel 5 News"]}, ["news-1", "news-3", "news-2"]),
    ({"lang": "es"}, ["news-2"]),
    ({"lang": "en"}, ["news-1", "news-3"]),
    ({"excerpt": "true"}, ["news-1", "news-2"]),
    ({"hide_rebuilt": "true"}, ["news-1", "news-2"]),
    ({"q": "flooding"}, ["news-1", "news-3"]),
    ({"q": "WESLACO flooding"}, ["news-1"]),
    ({"q": "inundacion"}, ["news-2"]),  # accents do not matter
    ({"q": "100%"}, []),
])
def test_each_filter(api_client, params, expected):
    assert ids(api_client, **params) == expected


@pytest.mark.parametrize("params", [
    {"topic": "fire"}, {"period": "2020-13"}, {"period": "july"}, {"group": "week"}, {"lang": "fr"}, {"limit": 201}, {"offset": -1},
    {"q": "x" * 201},
])
def test_a_bad_filter_is_a_422(api_client, params):
    assert api_client.get("/api/v1/news/explore", params=params).status_code == 422


# ---- counts ----

def test_an_option_counts_what_it_would_show_with_the_other_filters_kept(api_client):
    body = explore(api_client, excerpt="true", topic="flood")

    assert body["total"] == 1
    assert counts(body, "topic") == {"flood": 1, "rain": 1, "storm": 0, "drought": 0, "water_system": 1, "water": 0}  # with excerpts
    assert counts(body, "show") == {"excerpt": 1, "hide_rebuilt": 1}  # about flooding


def test_every_group_has_its_options(api_client):
    body = explore(api_client)

    assert list(body["options"]) == ["year", "topic", "kind", "outlet", "lang", "show"]
    assert counts(body, "year") == {"2020": 2, "2018": 1} and list(counts(body, "year")) == ["2020", "2018"]
    assert counts(body, "outlet") == {"KRGV Channel 5 News": 2, "ValleyCentral (KVEO, KGBT)": 1}
    assert counts(body, "kind") == {"news": 2, "official": 1} and counts(body, "lang") == {"en": 2, "es": 1}
    assert counts(body, "show") == {"excerpt": 2, "hide_rebuilt": 2}


def test_an_outlet_or_year_with_nothing_left_is_still_listed(api_client):
    body = explore(api_client, topic="storm")

    assert counts(body, "outlet") == {"ValleyCentral (KVEO, KGBT)": 1, "KRGV Channel 5 News": 0}
    assert counts(body, "year") == {"2020": 1, "2018": 0}


def test_months_count_the_filtered_stories(api_client):
    body = explore(api_client, excerpt="true")

    assert body["total"] == 2 and body["months"] == [{"month": "2018-06", "stories": 1}, {"month": "2020-07", "stories": 1}]


# ---- one period (a tab) at a time ----

def test_a_group_shows_its_newest_period_and_counts_stay_whole(api_client):
    body = explore(api_client, group="month")

    assert body["period"] == "2020-07" and body["period_total"] == 2 and [s["id"] for s in body["stories"]] == ["news-1", "news-3"]
    assert body["total"] == 3 and counts(body, "topic")["rain"] == 1  # the counts are of every match, not of the tab


@pytest.mark.parametrize("group, period, expected", [("month", "2018-06", ["news-2"]), ("year", "2018", ["news-2"]), ("year", "2020", ["news-1", "news-3"])])
def test_a_period_can_be_picked(api_client, group, period, expected):
    assert ids(api_client, group=group, period=period) == expected


@pytest.mark.parametrize("period", ["2011-01", "2018"])  # nothing there, or not a period of this group
def test_a_period_with_nothing_in_it_falls_back_to_the_newest(api_client, period):
    assert explore(api_client, group="month", period=period)["period"] == "2020-07"


def test_without_a_group_there_is_no_period(api_client):
    body = explore(api_client)

    assert body["period"] is None and body["period_total"] == 3


def test_when_nothing_matches_it_says_which_filter_to_drop(api_client):
    body = explore(api_client, lang="es", topic="storm")

    assert body["total"] == 0 and body["stories"] == []
    assert body["without"] == {"lang": 1, "topic": 1}  # what each filter's removal would show


# ---- pages ----

def test_pages_follow_on_and_a_limit_of_nothing_gives_only_the_counts(api_client):
    assert ids(api_client, limit=2) == ["news-1", "news-3"] and ids(api_client, limit=2, offset=2) == ["news-2"]
    body = explore(api_client, limit=0)
    assert body["stories"] == [] and body["total"] == 3


def test_stories_carry_the_other_outlets_and_the_rebuilt_flag(api_client):
    story = explore(api_client, topic="storm")["stories"][0]

    assert story["headline_from"] == "address" and story["also_reported_by"] == []


def test_without_a_news_table_it_is_empty(make_client, fixture_db):
    run(fixture_db, "drop table news_articles")

    body = make_client(fixture_db).get("/api/v1/news/explore").json()

    assert body["total"] == 0 and body["stories"] == [] and body["months"] == []


# ---- patterns ----

def test_places_and_water_towns_follow_every_filter(api_client, fixture_db):
    run(fixture_db, "update news_articles set places = 'Military Highway', matched_terms = 'boil water', city = 'Weslaco'")

    everything = api_client.get("/api/v1/news/patterns").json()
    only_2020 = api_client.get("/api/v1/news/patterns", params={"year": 2020, "kind": "news"}).json()

    assert everything["places"][0]["stories"] == 3 and only_2020["places"][0]["stories"] == 2
    assert everything["water_systems"][0]["stories"] == 3 and only_2020["water_systems"][0]["stories"] == 2
    assert only_2020["places"][0]["first"] == "2020-07-27"


def coverage(client, **params):
    body = client.get("/api/v1/news/patterns", params=params).json()
    return body["coverage_since"], {c["county"]: (c["stories"], c["claims"], c["nws_reports"]) for c in body["coverage"]}


def test_coverage_is_of_all_four_counties_most_stories_first(api_client):
    rows = api_client.get("/api/v1/news/patterns").json()["coverage"]

    assert [c["county"] for c in rows] == ["hidalgo", "cameron", "starr", "willacy"]


def test_without_a_year_coverage_starts_in_2017(api_client, fixture_db):
    run(fixture_db, "update news_articles set published_at = '2012-06-21' where id = 'news-2'")

    since, rows = coverage(api_client)

    assert since == 2017 and rows["hidalgo"] == (1, 3, 1)


def test_coverage_follows_the_filters_and_its_claims_and_reports_the_years(api_client):
    since, rows = coverage(api_client, year=2018)
    assert since is None and rows["hidalgo"] == (1, 1, 0) and rows["cameron"] == (0, 0, 0)

    assert coverage(api_client, topic="storm")[1]["hidalgo"][0] == 0 and coverage(api_client, topic="storm")[1]["cameron"][0] == 1
    assert coverage(api_client, year=[2018, 2020])[1]["hidalgo"] == (2, 3, 1)


def test_a_story_about_the_whole_valley_is_not_credited_to_any_one_county(api_client, fixture_db):
    run(fixture_db, "update news_articles set county = null, counties = '' where id = 'news-1'")

    assert coverage(api_client)[1]["hidalgo"][0] == 1
