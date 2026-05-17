import csv
import logging
import shutil
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from psycopg import Connection

from agent_platform.config import Settings, get_settings
from agent_platform.db import connect, migrate, reset_data, table_count

logger = logging.getLogger(__name__)

KAGGLE_DATASETS = ("dgawlik/nyse", "therohk/million-headlines")


@dataclass(frozen=True)
class IngestStats:
    fundamentals: int = 0
    prices: int = 0
    news: int = 0
    roots: tuple[str, ...] = ()


def ingest_all(settings: Settings | None = None) -> IngestStats:
    active_settings = settings or get_settings()
    migrate(active_settings)
    if active_settings.reload_data:
        reset_data(active_settings)

    roots = discover_data_roots(active_settings)
    logger.info("data roots discovered", extra={"_roots": [str(root) for root in roots]})

    stats = {"fundamentals": 0, "prices": 0, "news": 0}
    with connect(active_settings) as conn:
        if table_count(conn, "fundamentals") == 0:
            file_path = find_data_file(
                roots,
                [
                    "fundamentals.csv",
                    "nyse/fundamentals.csv",
                    "raw/nyse/fundamentals.csv",
                    "raw/fundamentals.csv",
                ],
            )
            stats["fundamentals"] = load_fundamentals(
                conn, file_path, active_settings.ingest_max_fundamental_rows
            )
        else:
            logger.info("fundamentals already loaded")

        if table_count(conn, "market_prices") == 0:
            file_path = find_data_file(
                roots,
                [
                    "prices-split-adjusted.csv",
                    "prices.csv",
                    "nyse/prices-split-adjusted.csv",
                    "nyse/prices.csv",
                    "raw/nyse/prices-split-adjusted.csv",
                    "raw/nyse/prices.csv",
                    "raw/prices-split-adjusted.csv",
                    "raw/prices.csv",
                ],
            )
            stats["prices"] = load_prices(conn, file_path, active_settings.ingest_max_price_rows)
        else:
            logger.info("market prices already loaded")

        if table_count(conn, "news_headlines") == 0:
            file_path = find_data_file(
                roots,
                [
                    "abcnews-date-text.csv",
                    "news_headlines.csv",
                    "million-headlines/abcnews-date-text.csv",
                    "news/abcnews-date-text.csv",
                    "raw/news/abcnews-date-text.csv",
                    "raw/abcnews-date-text.csv",
                    "raw/news_headlines.csv",
                ],
            )
            stats["news"] = load_news(conn, file_path, active_settings.ingest_max_news_rows)
        else:
            logger.info("news headlines already loaded")

    return IngestStats(
        fundamentals=stats["fundamentals"],
        prices=stats["prices"],
        news=stats["news"],
        roots=tuple(str(root) for root in roots),
    )


def discover_data_roots(settings: Settings) -> list[Path]:
    roots: list[Path] = []
    if settings.enable_kaggle_download:
        roots.extend(download_kaggle_datasets(settings.data_dir))
    roots.append(settings.data_dir)
    if not settings.require_kaggle_data:
        roots.append(settings.sample_data_dir)
    return [root for root in roots if root.exists()]


def download_kaggle_datasets(data_dir: Path) -> list[Path]:
    try:
        import kagglehub
    except ImportError as exc:  # pragma: no cover - dependency installed in container
        logger.warning("kagglehub not installed; skipping Kaggle download", extra={"_error": str(exc)})
        return []

    downloaded: list[Path] = []
    cache_dir = data_dir / "raw" / "kaggle"
    cache_dir.mkdir(parents=True, exist_ok=True)
    for dataset in KAGGLE_DATASETS:
        try:
            source_path = Path(kagglehub.dataset_download(dataset))
            target_path = cache_dir / dataset.replace("/", "_")
            if not target_path.exists():
                shutil.copytree(source_path, target_path)
            downloaded.append(target_path)
            logger.info("downloaded Kaggle dataset", extra={"_dataset": dataset, "_path": str(target_path)})
        except Exception as exc:  # pragma: no cover - depends on network/credentials
            logger.warning(
                "Kaggle dataset unavailable; falling back to mounted/sample data",
                extra={"_dataset": dataset, "_error": repr(exc)},
            )
    return downloaded


def find_data_file(roots: list[Path], candidates: list[str]) -> Path:
    for root in roots:
        for candidate in candidates:
            path = root / candidate
            if path.exists() and path.is_file():
                return path
    searched = [str(root / candidate) for root in roots for candidate in candidates]
    raise FileNotFoundError(f"could not find dataset file; searched {searched}")


def load_fundamentals(conn: Connection, path: Path, max_rows: int = 0) -> int:
    processed = 0
    batch: list[dict[str, Any]] = []
    with open_csv(path) as reader:
        for row in reader:
            ticker = pick(row, "Ticker Symbol", "ticker", "symbol")
            period_ending = parse_date(pick(row, "Period Ending", "period_ending", "date"))
            if not ticker or not period_ending:
                continue
            batch.append(
                {
                    "ticker": ticker.upper(),
                    "period_ending": period_ending,
                    "total_revenue": parse_decimal(pick(row, "Total Revenue", "total_revenue")),
                    "net_income": parse_decimal(pick(row, "Net Income", "net_income")),
                    "total_assets": parse_decimal(pick(row, "Total Assets", "total_assets")),
                    "total_liabilities": parse_decimal(pick(row, "Total Liabilities", "total_liabilities")),
                    "cash_and_equivalents": parse_decimal(
                        pick(row, "Cash and Cash Equivalents", "cash_and_equivalents")
                    ),
                    "operating_income": parse_decimal(pick(row, "Operating Income", "operating_income")),
                    "source_file": str(path),
                }
            )
            processed += 1
            if len(batch) >= 1_000:
                insert_fundamentals(conn, batch)
                batch.clear()
            if max_rows and processed >= max_rows:
                break
    if batch:
        insert_fundamentals(conn, batch)
    logger.info("fundamentals loaded", extra={"_rows": processed, "_file": str(path)})
    return processed


def load_prices(conn: Connection, path: Path, max_rows: int = 0) -> int:
    processed = 0
    batch: list[dict[str, Any]] = []
    with open_csv(path) as reader:
        for row in reader:
            ticker = pick(row, "symbol", "ticker", "Ticker Symbol")
            trade_date = parse_date(pick(row, "date", "Date", "trade_date"))
            if not ticker or not trade_date:
                continue
            batch.append(
                {
                    "ticker": ticker.upper(),
                    "trade_date": trade_date,
                    "open_price": parse_decimal(pick(row, "open", "Open", "open_price")),
                    "close_price": parse_decimal(pick(row, "close", "Close", "close_price")),
                    "low_price": parse_decimal(pick(row, "low", "Low", "low_price")),
                    "high_price": parse_decimal(pick(row, "high", "High", "high_price")),
                    "volume": parse_int(pick(row, "volume", "Volume")),
                    "source_file": str(path),
                }
            )
            processed += 1
            if len(batch) >= 5_000:
                insert_prices(conn, batch)
                batch.clear()
            if max_rows and processed >= max_rows:
                break
    if batch:
        insert_prices(conn, batch)
    logger.info("market prices loaded", extra={"_rows": processed, "_file": str(path)})
    return processed


def load_news(conn: Connection, path: Path, max_rows: int = 0) -> int:
    processed = 0
    batch: list[dict[str, Any]] = []
    with open_csv(path) as reader:
        for row in reader:
            headline = pick(row, "headline_text", "headline", "Headline")
            published_on = parse_date(pick(row, "publish_date", "published_on", "date", "Date"))
            if not headline or not published_on:
                continue
            batch.append(
                {
                    "published_on": published_on,
                    "headline": headline.strip(),
                    "source_file": str(path),
                }
            )
            processed += 1
            if len(batch) >= 5_000:
                insert_news(conn, batch)
                batch.clear()
            if max_rows and processed >= max_rows:
                break
    if batch:
        insert_news(conn, batch)
    logger.info("news headlines loaded", extra={"_rows": processed, "_file": str(path)})
    return processed


def insert_fundamentals(conn: Connection, rows: list[dict[str, Any]]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO fundamentals (
                ticker, period_ending, total_revenue, net_income, total_assets,
                total_liabilities, cash_and_equivalents, operating_income, source_file
            )
            VALUES (
                %(ticker)s, %(period_ending)s, %(total_revenue)s, %(net_income)s, %(total_assets)s,
                %(total_liabilities)s, %(cash_and_equivalents)s, %(operating_income)s, %(source_file)s
            )
            ON CONFLICT (ticker, period_ending) DO UPDATE SET
                total_revenue = EXCLUDED.total_revenue,
                net_income = EXCLUDED.net_income,
                total_assets = EXCLUDED.total_assets,
                total_liabilities = EXCLUDED.total_liabilities,
                cash_and_equivalents = EXCLUDED.cash_and_equivalents,
                operating_income = EXCLUDED.operating_income,
                source_file = EXCLUDED.source_file,
                ingested_at = now()
            """,
            rows,
        )
    conn.commit()


def insert_prices(conn: Connection, rows: list[dict[str, Any]]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO market_prices (
                ticker, trade_date, open_price, close_price, low_price, high_price, volume, source_file
            )
            VALUES (
                %(ticker)s, %(trade_date)s, %(open_price)s, %(close_price)s,
                %(low_price)s, %(high_price)s, %(volume)s, %(source_file)s
            )
            ON CONFLICT (ticker, trade_date) DO UPDATE SET
                open_price = EXCLUDED.open_price,
                close_price = EXCLUDED.close_price,
                low_price = EXCLUDED.low_price,
                high_price = EXCLUDED.high_price,
                volume = EXCLUDED.volume,
                source_file = EXCLUDED.source_file,
                ingested_at = now()
            """,
            rows,
        )
    conn.commit()


def insert_news(conn: Connection, rows: list[dict[str, Any]]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO news_headlines (published_on, headline, source_file)
            VALUES (%(published_on)s, %(headline)s, %(source_file)s)
            ON CONFLICT (published_on, headline) DO NOTHING
            """,
            rows,
        )
    conn.commit()


@contextmanager
def open_csv(path: Path):
    handle = path.open("r", encoding="utf-8-sig", errors="replace", newline="")
    try:
        yield csv.DictReader(handle)
    finally:
        handle.close()


def pick(row: dict[str, str], *names: str) -> str | None:
    normalized = {key.strip().lower(): value for key, value in row.items() if key is not None}
    for name in names:
        value = normalized.get(name.strip().lower())
        if value is not None and value != "":
            return value
    return None


def parse_decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    cleaned = str(value).strip().replace(",", "")
    if not cleaned or cleaned.lower() in {"nan", "none", "null"}:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def parse_int(value: str | None) -> int | None:
    decimal_value = parse_decimal(value)
    if decimal_value is None:
        return None
    return int(decimal_value)


def parse_date(value: str | None):
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if cleaned.isdigit() and len(cleaned) == 8:
        return datetime.strptime(cleaned, "%Y%m%d").date()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None
