import argparse
import json
import sys
import time
from typing import Any

import httpx

from agent_platform.config import get_settings
from agent_platform.db import migrate, wait_for_database
from agent_platform.ingest import ingest_all
from agent_platform.logging import configure_logging


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = argparse.ArgumentParser(description="Agent platform command line")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="run the agent through the API service")
    run_parser.add_argument("--task", required=True)
    run_parser.add_argument("--ticker", default=None)
    run_parser.add_argument("--news-query", default=None)
    run_parser.add_argument("--api-url", default=None)

    subparsers.add_parser("migrate", help="apply database schema")
    subparsers.add_parser("ingest", help="load datasets into Postgres")

    args = parser.parse_args(argv)
    if args.command == "run":
        return run_agent(args)
    if args.command == "migrate":
        settings = get_settings()
        wait_for_database(settings)
        migrate(settings)
        print("migration complete")
        return 0
    if args.command == "ingest":
        stats = ingest_all(get_settings())
        print(json.dumps(stats.__dict__, indent=2))
        return 0
    parser.error("unknown command")
    return 2


def run_agent(args: argparse.Namespace) -> int:
    settings = get_settings()
    api_url = (args.api_url or settings.agent_api_url).rstrip("/")
    wait_for_api(api_url, settings.request_timeout_seconds)
    payload: dict[str, Any] = {"task": args.task, "ticker": args.ticker, "news_query": args.news_query}
    with httpx.Client(timeout=settings.request_timeout_seconds) as client:
        response = client.post(f"{api_url}/agent/run", json=payload)
        response.raise_for_status()
        result = response.json()
    print(json.dumps(result, indent=2))
    return 0


def wait_for_api(api_url: str, timeout_seconds: float) -> None:
    deadline = time.monotonic() + max(timeout_seconds, 5)
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with httpx.Client(timeout=2) as client:
                response = client.get(f"{api_url}/health")
                if response.status_code == 200:
                    return
        except Exception as exc:
            last_error = exc
        time.sleep(1)
    raise RuntimeError(f"API did not become ready at {api_url}") from last_error


if __name__ == "__main__":
    sys.exit(main())
