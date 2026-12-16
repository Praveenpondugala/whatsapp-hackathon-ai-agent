"""The backend serving the built dashboard itself (single-container deployments)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import static_site


@pytest.fixture
def site(tmp_path):
    build = tmp_path / "build"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_text("<html>dashboard</html>")
    (build / "assets" / "app.js").write_text("console.log(1)")
    (build / "logo.svg").write_text("<svg/>")
    (tmp_path / "secret.txt").write_text("outside the build")
    api = FastAPI()

    @api.get("/api/ping")
    def ping():
        return {"ok": True}

    assert static_site.mount(api, str(build))
    return TestClient(api)


def test_dashboard_pages_and_files_are_served(site):
    assert "dashboard" in site.get("/").text
    assert "dashboard" in site.get("/teams").text  # a dashboard route falls back to index.html
    js = site.get("/assets/app.js")
    assert js.status_code == 200 and "immutable" in js.headers["cache-control"]
    assert site.get("/logo.svg").text == "<svg/>"
    assert site.get("/").headers["cache-control"] == "no-cache"


def test_api_routes_win_and_unknown_api_paths_are_json_404s(site):
    assert site.get("/api/ping").json() == {"ok": True}
    r = site.get("/api/does-not-exist")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")


def test_files_outside_the_build_are_not_served(site):
    for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt", "/..%2fsecret.txt"):
        assert "outside the build" not in site.get(path).text, path


def test_nothing_is_mounted_without_a_build(tmp_path):
    assert static_site.mount(FastAPI(), str(tmp_path)) is False


def test_dashboard_pages_get_security_headers_but_api_responses_do_not():
    from fastapi import Response

    page, api = Response(), Response()
    static_site.add_page_headers(page, "/teams")
    static_site.add_page_headers(api, "/api/admin/teams")
    assert "script-src 'self'" in page.headers["content-security-policy"] and page.headers["x-frame-options"] == "DENY"
    assert "content-security-policy" not in api.headers
