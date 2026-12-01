"""The pages: the landing page ("/"), the map explorer ("/map"), claims & rainfall by year ("/claims"), trends ("/trends")
and water in the news ("/news").

Templates hold structure only; every piece of data on a page comes from the
JSON API, fetched by the page's scripts. Pages are revalidated on every load
(`no-cache`); the assets they reference are versioned and cached for a year.
Scripts import each other by plain relative path, so each page carries an import
map that sends those paths to the versioned URLs, and preloads them.
"""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates

from rgv_flood import data_access
from rgv_flood.assets import asset_url, module_graph
from rgv_flood.counties import COUNTIES, SHORT_NAMES
from rgv_flood.db import Db
from rgv_flood.i18n import load_catalog, t

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.globals.update(t=t, asset_url=asset_url, counties=COUNTIES, short_names=SHORT_NAMES)

# Runs before first paint so the page never flashes the wrong theme: light,
# unless the reader turned dark on before. Its hash is allowed by the
# content-security policy (see app.py); no other inline script runs.
THEME_BOOTSTRAP = (
    "(function(){try{if(localStorage.getItem('rgv-theme')==='dark')"
    "document.documentElement.dataset.theme='dark'}catch(e){}})();"
)


# Each page's own entry module is js/pages/<name>.js.
PAGE_NAMES = ("landing", "map", "claims", "trends", "news")


@lru_cache
def page_modules(page: str) -> tuple[str, tuple[str, ...]]:
    """(the page's import map, the versioned URLs of every module it runs)."""
    graph = module_graph(("js/store.js", f"js/pages/{page}.js"))
    imports = {f"/static/{path}": asset_url(path) for path in graph}
    return json.dumps({"imports": imports}, separators=(",", ":")), tuple(imports.values())


def inline_script_hashes() -> list[str]:
    """The inline scripts the content-security policy allows: the theme bootstrap and each page's import map."""
    scripts = [THEME_BOOTSTRAP, *(page_modules(page)[0] for page in PAGE_NAMES)]
    return ["sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() for s in scripts]


def _built_label(db) -> str | None:
    stamp = data_access.built_at(db) if db.exists else None
    if not stamp:
        return None
    when = datetime.fromisoformat(stamp)
    return t("footer.built", date=f"{when:%b} {when.day}, {when.year}")


def _render(request: Request, template: str, db, nav_active: str, **context):
    import_map, preload = page_modules(template.removesuffix(".html"))
    response = templates.TemplateResponse(request, template, {
        "nav_active": nav_active,
        "theme_bootstrap": THEME_BOOTSTRAP,
        "import_map": import_map,
        "preload_modules": preload,
        "catalog": load_catalog(),
        "data_ready": db.exists,
        "chat_enabled": request.app.state.chat is not None,
        "settings": request.app.state.settings,
        **context,
    })
    response.headers["Cache-Control"] = "no-cache"
    return response


@router.get("/", include_in_schema=False)
def landing_page(request: Request, db: Db):
    return _render(request, "landing.html", db, "home")


@router.get("/map", include_in_schema=False)
def map_page(request: Request, db: Db):
    return _render(request, "map.html", db, "map")


@router.get("/trends", include_in_schema=False)
def trends_page(request: Request, db: Db):
    return _render(request, "trends.html", db, "trends", built_label=_built_label(db))


@router.get("/news", include_in_schema=False)
def news_page(request: Request, db: Db):
    return _render(request, "news.html", db, "news", built_label=_built_label(db))


@router.get("/claims", include_in_schema=False)
def claims_page(request: Request, db: Db):
    return _render(request, "claims.html", db, "claims", built_label=_built_label(db))
