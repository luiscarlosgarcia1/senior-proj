"""Moving between pages must not re-ask the server about scripts and fonts the browser already holds.

Every module a page runs and every font is requested under a versioned address (cached for a year), and the page names
its modules up front so a first visit fetches them together.
"""

import base64
import hashlib
import json
import re

import pytest

from rgv_flood import cli
from rgv_flood.assets import STATIC_ROOT, asset_url
from rgv_flood.vendor import LOCK_FILE

PAGES = {"/": "landing", "/map": "map", "/claims": "claims", "/trends": "trends", "/news": "news"}
STATIC_IMPORT = re.compile(r"""^\s*(?:import|export)\b[^;'"]*?["'](\.{1,2}/[^"']+)["']""", re.MULTILINE)


def modules_run_by(page):
    """The static paths of every module the page's scripts end up importing, entries included."""
    found, waiting = set(), [STATIC_ROOT / "js/store.js", STATIC_ROOT / f"js/pages/{page}.js"]
    while waiting:
        module = waiting.pop().resolve()
        if module not in found:
            found.add(module)
            waiting += [module.parent / target for target in STATIC_IMPORT.findall(module.read_text(encoding="utf-8"))]
    return {module.relative_to(STATIC_ROOT.resolve()).as_posix() for module in found}


def import_map(html):
    return re.search(r'<script type="importmap">(.*?)</script>', html, re.DOTALL).group(1)


@pytest.mark.parametrize("url, page", PAGES.items())
def test_every_module_of_a_page_is_mapped_to_its_versioned_address(api_client, url, page):
    html = api_client.get(url).text
    modules = modules_run_by(page)

    assert json.loads(import_map(html)) == {"imports": {f"/static/{path}": asset_url(path) for path in modules}}
    assert all("?v=" in asset_url(path) for path in modules)


@pytest.mark.parametrize("url, page", PAGES.items())
def test_a_page_names_its_modules_up_front(api_client, url, page):
    html = api_client.get(url).text

    preloaded = re.findall(r'<link rel="modulepreload" href="([^"]+)">', html)
    assert sorted(preloaded) == sorted(asset_url(path) for path in modules_run_by(page))
    # a browser ignores an import map that comes after a module has started loading
    assert html.index('type="importmap"') < html.index('rel="modulepreload"') < html.index('type="module"')


@pytest.mark.parametrize("url", PAGES)
def test_the_content_policy_allows_the_page_its_import_map(api_client, url):
    response = api_client.get(url)

    digest = base64.b64encode(hashlib.sha256(import_map(response.text).encode()).digest()).decode()
    assert f"'sha256-{digest}'" in response.headers["content-security-policy"]


def test_fonts_are_asked_for_by_version(api_client):
    css = (STATIC_ROOT / "css/input.css").read_text(encoding="utf-8")
    pinned = {entry["path"]: entry["sha256"][:10] for entry in json.loads(LOCK_FILE.read_text())["files"]
              if entry["path"].startswith("fonts/")}

    assert dict(re.findall(r'url\("\.\./(fonts/[^"?]+)\?v=([0-9a-f]+)"\)', css)) == pinned
    # the preload has to be the very address the stylesheet asks for, or the font is fetched twice
    first = "fonts/public-sans-latin-400-normal.woff2"
    assert f'<link rel="preload" href="/static/{first}?v={pinned[first]}"' in api_client.get("/").text


def test_dev_restarts_when_a_script_changes(monkeypatch):
    """Script addresses are worked out once per process, so a kept process would serve the old script."""
    started = {}
    monkeypatch.setattr(cli.vendor, "fetch_all", list)
    monkeypatch.setattr(cli.assets, "tailwind_command", lambda **_: ["tailwind"])
    monkeypatch.setattr(cli.subprocess, "Popen", lambda command: type("Watcher", (), {"terminate": lambda self: None})())
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **options: started.update(options))

    cli.dev()

    assert {"*.js", "*.mjs"} <= set(started["reload_includes"])
