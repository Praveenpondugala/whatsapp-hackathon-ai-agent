"""Serve the built dashboard from the backend itself (single-container deployments, e.g. a free demo host).

docker-compose serves the dashboard with nginx instead and leaves STATIC_DIR empty. Here every path that isn't
an API, webhook or health route returns a file from the build, or index.html for a dashboard page (the
dashboard routes in the browser). The security headers match frontend/nginx.conf.
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
# Paths that belong to the backend: an unknown one is a JSON 404, never the dashboard's index.html.
BACKEND_PREFIXES = ("api/", "webhook", "health", "docs", "openapi.json")


def mount(app: FastAPI, directory: str) -> bool:
    root = Path(directory).resolve()
    index = root / "index.html"
    if not index.is_file():
        return False

    @app.get("/{path:path}", include_in_schema=False)
    def dashboard(path: str):
        if path.startswith(BACKEND_PREFIXES):
            raise HTTPException(404, "Not found")
        target = (root / path).resolve()
        # A request can't climb out of the build folder with "..".
        if path and target.is_file() and root in target.parents:
            headers = {"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("assets/") else {}
            return FileResponse(target, headers=headers)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return True


def add_page_headers(response, path: str) -> None:
    """Headers nginx adds to dashboard pages (not to API responses)."""
    if not path.startswith(("/api/", "/webhook", "/health")):
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
