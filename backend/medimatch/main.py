from contextlib import asynccontextmanager
import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException
import yaml

from . import assessments, auth, directory, intake, privacy, reports
from .clinical import ClinicalCatalog
from .core import ROOT, Problem, Services, Settings
from .storage import ObjectStore


log = logging.getLogger("medimatch")
ERROR_TYPE = "application/problem+json"


def problem_response(request, status, code, detail, fields=None):
    request_id = getattr(request.state, "request_id", str(uuid4()))
    content = {"type": "about:blank", "title": code.replace("_", " ").capitalize(),
               "status": status, "code": code, "detail": detail, "requestId": request_id}
    if fields:
        content["invalidFields"] = fields
    headers = {"Cache-Control": "no-store", "X-Request-ID": request_id, "X-Content-Type-Options": "nosniff"}
    if status in (429, 503):
        headers["Retry-After"] = "60" if status == 429 else "5"
    return JSONResponse(content, status, headers=headers, media_type=ERROR_TYPE)


def create_app(settings: Settings | None = None) -> FastAPI:
    contract = yaml.safe_load((ROOT / "docs" / "openapi.yaml").read_text(encoding="utf-8"))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg = settings or Settings()
        svc = Services(cfg)
        svc.contract = contract
        svc.clinical_catalog = None if cfg.synthetic_only else ClinicalCatalog.load(cfg.clinical_rules_file)
        svc.pool.open(wait=True)
        try:
            app.state.services = svc
            app.state.store = ObjectStore(svc)
            with svc.transaction() as conn:
                conn.execute("SELECT postgis_version()").fetchone()
            yield
        finally:
            svc.pool.close()

    app = FastAPI(title="MediMatch API", version=contract["info"]["version"], lifespan=lifespan,
                  openapi_url="/api/v1/openapi.json", docs_url="/api/v1/docs", redoc_url=None)
    # Relative contract server preserves the deployment prefix used by Swagger UI and generated clients.
    app.openapi = lambda: contract

    @app.middleware("http")
    async def guard(request: Request, call_next):
        request.state.request_id = str(uuid4())
        if request.app.state.services.settings.public_demo:
            path = request.url.path
            public_read = request.method == "GET" and (path.startswith("/api/v1/directory/") or
                path.startswith("/api/v1/demo/examples/") or path == "/api/v1/health")
            directory_search = request.method == "POST" and path == "/api/v1/directory/search"
            if not (public_read or directory_search):
                return problem_response(request, 403, "public_demo", "This public demo only accepts directory searches and built-in examples.")
        size = request.headers.get("content-length")
        try:
            if size and int(size) > 16 * 1024 * 1024:
                return problem_response(request, 413, "request_size", "The request exceeds the upload limit.")
        except ValueError:
            return problem_response(request, 400, "content_length", "Request size header is invalid.")
        try:
            response = await call_next(request)
        except Exception as exc:
            # Prevent ASGI server tracebacks from printing validation input or SQL details.
            log.error("Request failed: error=%s id=%s", type(exc).__name__, request.state.request_id)
            return problem_response(request, 500, "internal_error", "The request could not be completed.")
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(Problem)
    async def mapped(request, exc):
        return problem_response(request, exc.status, exc.code, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        # Error locations may contain attacker-chosen keys. Normalize unknown components.
        known = {"body", "query", "header", "path", "cookie"}
        fields = [{"pointer": "/" + (str(item["loc"][0]) if item["loc"] and item["loc"][0] in known else "request"),
                   "code": str(item["type"])} for item in exc.errors()[:20]]
        return problem_response(request, 422, "invalid_request", "Request values failed validation.", fields)

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return problem_response(request, exc.status_code, "http_error", "The request could not be completed.")

    @app.exception_handler(PoolTimeout)
    @app.exception_handler(OperationalError)
    async def unavailable(request, _exc):
        return problem_response(request, 503, "database_unavailable", "A required service is currently unavailable.")

    @app.get("/api/v1/health", status_code=204)
    def health():
        return None

    for module in (auth, intake, reports, assessments, privacy, directory):
        app.include_router(module.router, prefix="/api/v1")
    from .admin import router as admin_router
    app.include_router(admin_router, prefix="/api/v1")
    return app


app = create_app()
