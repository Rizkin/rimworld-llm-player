"""Local read-only command center. Bind to 127.0.0.1 only."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from rimplayer.dashboard import routes
from rimplayer.ledger import Ledger

_PACKAGE_DIST = Path(__file__).resolve().parents[3] / "dashboard" / "dist"
_RUN_PAGE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


def ensure_schema(db_path: Path) -> None:
    """Create dashboard tables on an existing ledger. Does not touch RimWorld."""
    ledger = Ledger(db_path)
    ledger.close()


def create_app(
    db_path: Path,
    dist: Path | None = None,
    config_dir: Path | None = None,
    *,
    controller_db_path: Path | None = None,
    intelligence_db_path: Path | None = None,
) -> FastAPI:
    ensure_schema(db_path)
    static = dist if dist is not None else _PACKAGE_DIST
    routes.configure(
        db_path,
        static if static.exists() else None,
        config_dir,
        controller_db_path=controller_db_path if controller_db_path is not None else db_path,
        intelligence_db_path=intelligence_db_path,
    )
    app = FastAPI(title="RimWorld AFK command center", docs_url=None, redoc_url=None)
    app.include_router(routes.router)
    if static.exists():
        assets = static / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        def _ui() -> FileResponse:
            page = routes.index_file()
            if page is None:
                raise HTTPException(status_code=404, detail="dashboard ui is not built")
            return page

        @app.get("/")
        def index() -> FileResponse:
            return _ui()

        @app.get("/run/{run_id}")
        def run_page(run_id: str) -> FileResponse:
            if not _RUN_PAGE.match(run_id):
                raise HTTPException(status_code=404, detail="unknown run")
            return _ui()

        @app.get("/overview")
        @app.get("/colony")
        @app.get("/feed")
        @app.get("/strategy")
        @app.get("/colonists")
        @app.get("/timeline")
        @app.get("/system")
        @app.get("/runs")
        @app.get("/dialogs")
        def ui_page() -> FileResponse:
            return _ui()

    return app
