"""/api/v1/news: water-related news stories and official announcements, linked to the publisher."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field

from rgv_flood import data_access
from rgv_flood.api.models import (
    County,
    NewsArticle,
    NewsExplore,
    NewsInsights,
    NewsPatterns,
    NewsTimelineDay,
)
from rgv_flood.caching import conditional_json
from rgv_flood.db import Db

Topic = Literal["flood", "rain", "storm", "drought", "water_system", "water"]
Kind = Literal["news", "official"]

router = APIRouter()
MAX_AGE = 60


@router.get("/news", response_model=list[NewsArticle])
def news(
    request: Request,
    db: Db,
    county: County | None = None,
    year: Annotated[int | None, Query(ge=1990, le=2100)] = None,
    topic: Topic | None = None,
    kind: Kind | None = None,
    publisher: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=data_access.NEWS_LIMIT)] = data_access.NEWS_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Stories newest first, a page at a time (`limit` of them after the first `offset`)."""
    rows = data_access.news_articles(db, county, year, topic, kind, publisher, limit, offset)
    return conditional_json(request, [NewsArticle(**row) for row in rows], MAX_AGE)


def news_filters(
    q: Annotated[str, Query(max_length=200)] = "",
    year: Annotated[list[Annotated[int, Field(ge=1990, le=2100)]] | None, Query()] = None,
    topic: Annotated[list[Topic] | None, Query()] = None,
    kind: Annotated[list[Kind] | None, Query()] = None,
    outlet: Annotated[list[Annotated[str, Field(max_length=200)]] | None, Query()] = None,
    lang: Annotated[list[Literal["en", "es"]] | None, Query()] = None,
    excerpt: bool = False,
    hide_rebuilt: bool = False,
) -> data_access.NewsFilters:
    """The explorer's filters; give a parameter more than once for alternatives."""
    return data_access.NewsFilters(
        q, *(tuple(values or ()) for values in (year, topic, kind, outlet, lang)), excerpt, hide_rebuilt,
    )


Filters = Annotated[data_access.NewsFilters, Depends(news_filters)]


def _end_of_last_month() -> date:
    return datetime.now(UTC).date().replace(day=1) - timedelta(days=1)


@router.get("/news/explore", response_model=NewsExplore)
def news_explore(
    request: Request, db: Db, filters: Filters,
    limit: Annotated[int, Query(ge=0, le=data_access.NEWS_LIMIT)] = 50, offset: Annotated[int, Query(ge=0)] = 0,
    group: Literal["month", "year"] | None = None, period: Annotated[str, Query(pattern=r"^(\d{4}(-(0[1-9]|1[0-2]))?)?$")] = "",
):
    """A page of the stories that pass every filter (of one month or year, when grouped), with counts over the whole archive."""
    return conditional_json(request, NewsExplore(**data_access.news_explore(db, filters, limit, offset, group, period)), MAX_AGE)


@router.get("/news/patterns", response_model=NewsPatterns)
def news_patterns(request: Request, db: Db, filters: Filters):
    """Places, water-service problems and every county's coverage in the filtered stories."""
    return conditional_json(request, NewsPatterns(**data_access.news_patterns(db, filters, _end_of_last_month())), MAX_AGE)


@router.get("/news/insights", response_model=NewsInsights)
def news_insights(request: Request, db: Db, county: County | None = None):
    """What the news archive shows from 2017 through last month, set against rain, NWS reports and claims."""
    body = NewsInsights(**data_access.news_insights(db, county, _end_of_last_month()))
    return conditional_json(request, body, 300)


@router.get("/news/timeline", response_model=list[NewsTimelineDay])
def news_timeline(request: Request, db: Db, start: date, end: date, county: County | None = None):
    """Every day from `start` to `end` (at most a month) with the stories published that day."""
    if end < start or (end - start).days >= data_access.TIMELINE_MAX_DAYS:
        raise HTTPException(422, f"end must be on or after start, and at most {data_access.TIMELINE_MAX_DAYS} days later")
    days = data_access.news_timeline(db, start, end, county)
    return conditional_json(request, [NewsTimelineDay(**day) for day in days], MAX_AGE)
