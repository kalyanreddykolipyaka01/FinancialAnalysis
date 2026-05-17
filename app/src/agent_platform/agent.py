import json
import re
import uuid
from typing import Any

from psycopg.types.json import Jsonb

from agent_platform.config import Settings, get_settings
from agent_platform.db import connect
from agent_platform.llm import LLMGatewayClient
from agent_platform.models import AgentResult, CompletionRequest
from agent_platform.tools import get_fundamentals, get_price_history, search_news


TICKER_PATTERN = re.compile(r"\b[A-Z]{1,5}\b")
STOPWORDS = {"A", "AI", "AND", "FOR", "THE", "USE", "WITH"}
COMPANY_ALIASES = {
    "AAPL": "Apple",
    "MSFT": "Microsoft",
}


class AgentRunner:
    def __init__(self, settings: Settings | None = None, llm_client: LLMGatewayClient | None = None) -> None:
        self.settings = settings or get_settings()
        self.llm_client = llm_client or LLMGatewayClient(self.settings)

    def run(self, task: str, ticker: str | None = None, news_query: str | None = None) -> AgentResult:
        selected_ticker = (ticker or infer_ticker(task) or "AAPL").upper()
        query = news_query or COMPANY_ALIASES.get(selected_ticker, selected_ticker)

        with connect(self.settings) as conn:
            fundamentals = get_fundamentals(conn, selected_ticker, limit=4)
            prices = get_price_history(conn, selected_ticker, limit=30)
            headlines = search_news(conn, query=query, limit=8)

            tool_payload: dict[str, Any] = {
                "fundamentals": fundamentals,
                "price_history": prices,
                "news_headlines": headlines,
            }
            completion = self.llm_client.complete(
                CompletionRequest(
                    system_prompt=system_prompt(),
                    user_prompt=user_prompt(task, selected_ticker, tool_payload),
                    metadata={"ticker": selected_ticker, "tool_count": 3},
                )
            )
            run_id = str(uuid.uuid4())
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO agent_runs (id, task, ticker, tool_payload, llm_provider, answer)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        run_id,
                        task,
                        selected_ticker,
                        Jsonb(tool_payload),
                        completion.provider,
                        completion.text,
                    ),
                )
            conn.commit()

        return AgentResult(
            run_id=run_id,
            task=task,
            ticker=selected_ticker,
            answer=completion.text,
            llm_provider=completion.provider,
            tool_calls=["get_fundamentals", "get_price_history", "search_news"],
            tool_payload=tool_payload,
        )


def infer_ticker(task: str) -> str | None:
    for match in TICKER_PATTERN.findall(task.upper()):
        if match not in STOPWORDS:
            return match
    return None


def system_prompt() -> str:
    return (
        "You are a financial analysis agent. Use only the supplied tool results. "
        "Call out missing or stale data explicitly. Avoid investment advice and produce a concise, "
        "evidence-backed response with the key fundamentals, recent price context, and relevant news."
    )


def user_prompt(task: str, ticker: str, tool_payload: dict[str, Any]) -> str:
    return (
        f"Task: {task}\n"
        f"Ticker: {ticker}\n"
        "Tool payload JSON:\n"
        f"{json.dumps(tool_payload, indent=2, sort_keys=True)}"
    )
