import logging
import time
from contextlib import contextmanager
from collections.abc import Iterator

import psycopg
from psycopg import Connection
from psycopg.rows import dict_row

from agent_platform.config import Settings, get_settings

logger = logging.getLogger(__name__)

COUNTABLE_TABLES = {"fundamentals", "market_prices", "news_headlines", "agent_runs"}


@contextmanager
def connect(settings: Settings | None = None) -> Iterator[Connection]:
    active_settings = settings or get_settings()
    with psycopg.connect(active_settings.database_url, row_factory=dict_row) as conn:
        yield conn


def wait_for_database(settings: Settings | None = None, timeout_seconds: int = 90) -> None:
    active_settings = settings or get_settings()
    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with connect(active_settings) as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
            return
        except Exception as exc:  # pragma: no cover - exercised in container startup
            last_error = exc
            time.sleep(1)
    raise RuntimeError(f"database did not become ready within {timeout_seconds}s") from last_error


def migrate(settings: Settings | None = None) -> None:
    active_settings = settings or get_settings()
    with connect(active_settings) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS fundamentals (
                    ticker TEXT NOT NULL,
                    period_ending DATE NOT NULL,
                    total_revenue NUMERIC,
                    net_income NUMERIC,
                    total_assets NUMERIC,
                    total_liabilities NUMERIC,
                    cash_and_equivalents NUMERIC,
                    operating_income NUMERIC,
                    source_file TEXT NOT NULL,
                    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (ticker, period_ending)
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS market_prices (
                    ticker TEXT NOT NULL,
                    trade_date DATE NOT NULL,
                    open_price NUMERIC,
                    close_price NUMERIC,
                    low_price NUMERIC,
                    high_price NUMERIC,
                    volume BIGINT,
                    source_file TEXT NOT NULL,
                    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (ticker, trade_date)
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS news_headlines (
                    id BIGSERIAL PRIMARY KEY,
                    published_on DATE NOT NULL,
                    headline TEXT NOT NULL,
                    source_file TEXT NOT NULL,
                    ingested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    search_vector TSVECTOR GENERATED ALWAYS AS (
                        to_tsvector('english', coalesce(headline, ''))
                    ) STORED,
                    UNIQUE (published_on, headline)
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_runs (
                    id UUID PRIMARY KEY,
                    task TEXT NOT NULL,
                    ticker TEXT,
                    tool_payload JSONB NOT NULL,
                    llm_provider TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_prices_ticker_date ON market_prices (ticker, trade_date DESC)"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_fundamentals_ticker_period ON fundamentals (ticker, period_ending DESC)"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_news_headlines_date ON news_headlines (published_on DESC)"
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_news_headlines_search ON news_headlines USING GIN (search_vector)"
            )
        conn.commit()
    logger.info("database migration complete")


def reset_data(settings: Settings | None = None) -> None:
    active_settings = settings or get_settings()
    with connect(active_settings) as conn:
        with conn.cursor() as cur:
            cur.execute("TRUNCATE TABLE fundamentals, market_prices, news_headlines, agent_runs RESTART IDENTITY")
        conn.commit()
    logger.warning("data tables truncated for reload")


def table_count(conn: Connection, table: str) -> int:
    if table not in COUNTABLE_TABLES:
        raise ValueError(f"table is not countable: {table}")
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) AS count FROM {table}")
        row = cur.fetchone()
        return int(row["count"])
