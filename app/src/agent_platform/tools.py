from typing import Any

from psycopg import Connection


def get_fundamentals(conn: Connection, ticker: str, limit: int = 3) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                ticker,
                period_ending::text AS period_ending,
                total_revenue::float8 AS total_revenue,
                net_income::float8 AS net_income,
                total_assets::float8 AS total_assets,
                total_liabilities::float8 AS total_liabilities,
                cash_and_equivalents::float8 AS cash_and_equivalents,
                operating_income::float8 AS operating_income
            FROM fundamentals
            WHERE ticker = %s
            ORDER BY period_ending DESC
            LIMIT %s
            """,
            (ticker.upper(), limit),
        )
        return list(cur.fetchall())


def get_price_history(conn: Connection, ticker: str, limit: int = 30) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                ticker,
                trade_date::text AS trade_date,
                open_price::float8 AS open_price,
                close_price::float8 AS close_price,
                low_price::float8 AS low_price,
                high_price::float8 AS high_price,
                volume
            FROM market_prices
            WHERE ticker = %s
            ORDER BY trade_date DESC
            LIMIT %s
            """,
            (ticker.upper(), limit),
        )
        return list(cur.fetchall())


def search_news(conn: Connection, query: str | None, limit: int = 10) -> list[dict[str, Any]]:
    clean_query = (query or "").strip()
    with conn.cursor() as cur:
        if clean_query:
            cur.execute(
                """
                SELECT published_on::text AS published_on, headline
                FROM news_headlines
                WHERE search_vector @@ plainto_tsquery('english', %s)
                   OR headline ILIKE %s
                ORDER BY published_on DESC
                LIMIT %s
                """,
                (clean_query, f"%{clean_query}%", limit),
            )
        else:
            cur.execute(
                """
                SELECT published_on::text AS published_on, headline
                FROM news_headlines
                ORDER BY published_on DESC
                LIMIT %s
                """,
                (limit,),
            )
        return list(cur.fetchall())


def get_dataset_counts(conn: Connection) -> dict[str, int]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                (SELECT count(*) FROM fundamentals) AS fundamentals,
                (SELECT count(*) FROM market_prices) AS market_prices,
                (SELECT count(*) FROM news_headlines) AS news_headlines,
                (SELECT count(*) FROM agent_runs) AS agent_runs
            """
        )
        row = cur.fetchone()
        return {key: int(value) for key, value in row.items()}
