import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from agent_platform.agent import AgentRunner
from agent_platform.config import get_settings
from agent_platform.db import connect, migrate, wait_for_database
from agent_platform.ingest import ingest_all
from agent_platform.logging import configure_logging
from agent_platform.models import AgentResult, AgentTask
from agent_platform.tools import get_dataset_counts, get_fundamentals, get_price_history, search_news

logger = logging.getLogger(__name__)

HTTP_REQUESTS = Counter("api_http_requests_total", "HTTP requests", ["method", "path", "status"])
HTTP_LATENCY = Histogram("api_http_request_duration_seconds", "HTTP request duration", ["method", "path"])
TOOL_CALLS = Counter("api_tool_calls_total", "Tool calls", ["tool"])
AGENT_RUNS = Counter("api_agent_runs_total", "Agent runs", ["status"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings = get_settings()
    logger.info("api starting")
    wait_for_database(settings)
    migrate(settings)
    stats = ingest_all(settings)
    logger.info(
        "startup ingestion complete",
        extra={"_fundamentals": stats.fundamentals, "_prices": stats.prices, "_news": stats.news},
    )
    yield
    logger.info("api stopping")


app = FastAPI(title="Agent Platform API", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def observe_requests(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    path = getattr(route, "path", request.url.path)
    HTTP_REQUESTS.labels(request.method, path, str(response.status_code)).inc()
    HTTP_LATENCY.labels(request.method, path).observe(time.perf_counter() - started)
    return response


@app.get("/health")
def health() -> dict[str, object]:
    settings = get_settings()
    with connect(settings) as conn:
        counts = get_dataset_counts(conn)
    return {"status": "ok", "datasets": counts}


@app.get("/tools/fundamentals/{ticker}")
def fundamentals(ticker: str, limit: int = 3) -> list[dict[str, object]]:
    TOOL_CALLS.labels("get_fundamentals").inc()
    with connect(get_settings()) as conn:
        return get_fundamentals(conn, ticker, limit=max(1, min(limit, 20)))


@app.get("/tools/prices/{ticker}")
def prices(ticker: str, limit: int = 30) -> list[dict[str, object]]:
    TOOL_CALLS.labels("get_price_history").inc()
    with connect(get_settings()) as conn:
        return get_price_history(conn, ticker, limit=max(1, min(limit, 250)))


@app.get("/tools/news")
def news(query: str | None = None, limit: int = 10) -> list[dict[str, object]]:
    TOOL_CALLS.labels("search_news").inc()
    with connect(get_settings()) as conn:
        return search_news(conn, query=query, limit=max(1, min(limit, 100)))


@app.post("/agent/run", response_model=AgentResult)
def run_agent(task: AgentTask) -> AgentResult:
    try:
        result = AgentRunner(get_settings()).run(task.task, ticker=task.ticker, news_query=task.news_query)
        AGENT_RUNS.labels("ok").inc()
        return result
    except Exception as exc:
        AGENT_RUNS.labels("error").inc()
        logger.exception("agent run failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
