import logging
import time
import uuid
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

load_dotenv()

from backend.api import routes
from backend.api.schedules import router as schedules_router
from backend.api.security import RateLimiter
from backend.services.storage import Storage
from backend.settings import ROOT, load_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
access_log = logging.getLogger("access")
settings = load_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not settings.api_keys:
        logging.warning("APP_API_KEYS is not set: the API is open to anyone who can reach it.")
    try:
        await run_in_threadpool(routes.get_rag)
    except Exception:
        # Stay up so /ready can report it; the next /chat call retries.
        logging.exception("Knowledge base failed to load")
    yield


app = FastAPI(
    title="AI Maintenance Scheduling Assistant",
    description="Predictive maintenance + RAG-based assistant",
    version="2.0.0",
    lifespan=lifespan,
    docs_url=None if settings.production else "/docs",
    redoc_url=None,
    openapi_url=None if settings.production else "/openapi.json",
)
app.state.settings = settings
app.state.storage = Storage(settings.data_dir / "app.db")
app.state.chat_limiter = RateLimiter(settings.chat_rate_limit)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Request id, timing and basic security headers. Never logs bodies or query text."""
    request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response
    finally:
        access_log.info("id=%s method=%s path=%s status=%s ms=%.0f", request_id, request.method,
                        request.url.path, status, (time.perf_counter() - started) * 1000)


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-API-Key"],
)

app.include_router(routes.router)
app.include_router(schedules_router)


@app.get("/")
def root():
    return {"message": "AI Maintenance Assistant is running 🚀", "app": "/app/"}


@app.get("/health")
def health():
    """Liveness: the process is up."""
    return {"status": "ok"}


@app.get("/ready")
def ready(response: Response):
    """Readiness: the knowledge base is loaded, so /chat can answer."""
    loaded = routes.rag is not None
    response.status_code = 200 if loaded else 503
    return {"status": "ready" if loaded else "knowledge base not loaded"}


app.mount("/app", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
