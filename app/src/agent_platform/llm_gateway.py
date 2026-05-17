import json
import logging
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from agent_platform.config import get_settings
from agent_platform.logging import configure_logging
from agent_platform.models import CompletionRequest, CompletionResponse

logger = logging.getLogger(__name__)

LLM_REQUESTS = Counter("llm_gateway_requests_total", "LLM gateway requests", ["provider", "status"])
LLM_LATENCY = Histogram("llm_gateway_request_duration_seconds", "LLM gateway request duration", ["provider"])


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    logger.info("llm gateway starting")
    yield
    logger.info("llm gateway stopping")


app = FastAPI(title="Agent Platform LLM Gateway", version="0.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    settings = get_settings()
    provider = settings.llm_provider
    if provider == "openai" and not settings.openai_api_key:
        return {"status": "degraded", "provider": "openai", "reason": "missing OPENAI_API_KEY"}
    return {"status": "ok", "provider": provider}


@app.post("/complete", response_model=CompletionResponse)
async def complete(request: CompletionRequest) -> CompletionResponse:
    settings = get_settings()
    provider = settings.llm_provider
    started = time.perf_counter()
    try:
        if provider == "openai":
            result = await complete_openai(request)
        else:
            result = complete_stub(request)
        LLM_REQUESTS.labels(provider=result.provider, status="ok").inc()
        return result
    except HTTPException:
        LLM_REQUESTS.labels(provider=provider, status="error").inc()
        raise
    except Exception as exc:
        LLM_REQUESTS.labels(provider=provider, status="error").inc()
        logger.exception("llm completion failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    finally:
        LLM_LATENCY.labels(provider=provider).observe(time.perf_counter() - started)


async def complete_openai(request: CompletionRequest) -> CompletionResponse:
    settings = get_settings()
    if not settings.openai_api_key:
        raise HTTPException(status_code=400, detail="OPENAI_API_KEY is required when LLM_PROVIDER=openai")

    payload = {
        "model": settings.openai_model,
        "temperature": request.temperature,
        "messages": [
            {"role": "system", "content": request.system_prompt},
            {"role": "user", "content": request.user_prompt},
        ],
    }
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
        response = await client.post("https://api.openai.com/v1/chat/completions", json=payload, headers=headers)
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail={"provider_status": response.status_code, "body": response.text})
    body = response.json()
    text = body["choices"][0]["message"]["content"]
    return CompletionResponse(provider="openai", model=settings.openai_model, text=text)


def complete_stub(request: CompletionRequest) -> CompletionResponse:
    payload = extract_tool_payload(request.user_prompt)
    fundamentals = payload.get("fundamentals", [])
    prices = payload.get("price_history", [])
    headlines = payload.get("news_headlines", [])

    latest_fundamental = fundamentals[0] if fundamentals else {}
    latest_price = prices[0] if prices else {}
    oldest_price = prices[-1] if prices else {}

    revenue = latest_fundamental.get("total_revenue")
    net_income = latest_fundamental.get("net_income")
    liabilities = latest_fundamental.get("total_liabilities")
    assets = latest_fundamental.get("total_assets")
    close_latest = latest_price.get("close_price")
    close_oldest = oldest_price.get("close_price")

    price_change = None
    if isinstance(close_latest, (int, float)) and isinstance(close_oldest, (int, float)) and close_oldest:
        price_change = ((close_latest - close_oldest) / close_oldest) * 100

    lines = [
        "The agent retrieved fundamentals, price history, and headline data before producing this response.",
    ]
    if latest_fundamental:
        lines.append(
            f"Latest fundamentals period {latest_fundamental.get('period_ending')}: "
            f"revenue={format_number(revenue)}, net_income={format_number(net_income)}, "
            f"assets={format_number(assets)}, liabilities={format_number(liabilities)}."
        )
    else:
        lines.append("No fundamentals were available for the requested ticker.")

    if latest_price:
        price_line = (
            f"Latest close was {format_number(close_latest)} on {latest_price.get('trade_date')} "
            f"with volume={format_number(latest_price.get('volume'))}."
        )
        if price_change is not None:
            price_line += f" Across the retrieved window, close moved {price_change:.2f}%."
        lines.append(price_line)
    else:
        lines.append("No price history was available for the requested ticker.")

    if headlines:
        headline_text = "; ".join(f"{item.get('published_on')}: {item.get('headline')}" for item in headlines[:3])
        lines.append(f"Relevant headlines: {headline_text}.")
    else:
        lines.append("No matching headlines were found, so the news signal is inconclusive.")

    lines.append(
        "Overall, resilience should be judged from the balance between profitability, balance sheet leverage, "
        "recent price behavior, and whether news introduces event risk. This is not investment advice."
    )
    return CompletionResponse(provider="stub", model="deterministic-financial-summary", text="\n".join(lines))


def extract_tool_payload(prompt: str) -> dict[str, Any]:
    marker = "Tool payload JSON:"
    _, _, raw_json = prompt.partition(marker)
    if not raw_json:
        return {}
    try:
        return json.loads(raw_json.strip())
    except json.JSONDecodeError:
        return {}


def format_number(value: Any) -> str:
    if value is None:
        return "missing"
    if isinstance(value, (int, float)):
        if abs(value) >= 1_000_000_000:
            return f"{value / 1_000_000_000:.2f}B"
        if abs(value) >= 1_000_000:
            return f"{value / 1_000_000:.2f}M"
        return f"{value:,.2f}"
    return str(value)


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
