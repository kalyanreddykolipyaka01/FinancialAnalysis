# Agent Platform Infrastructure

Docker Compose stack for a local AI-agent platform that can ingest market and news data, expose those datasets as tools, make an LLM call through a gateway, and return an evidence-backed agent response.

## Run

```bash
docker compose up --build
```

That single command starts:

- Postgres for structured market/news data
- Redis as a placeholder for shared runtime state and future queues
- API service exposing data tools and `/agent/run`
- LLM gateway service
- Prometheus and Grafana for metrics
- A one-shot `agent` service that runs the end-to-end demo

The default run uses the sample CSVs in `app/sample_data` and the deterministic `stub` LLM provider so the stack works without secrets. To use a real hosted LLM:

```bash
cp .env.example .env
# edit .env
LLM_PROVIDER=openai
AGENT_OPENAI_API_KEY=...
docker compose up --build
```

## Use Kaggle Data

The assignment datasets are:

- NYSE market data: `dgawlik/nyse`
- News headlines: `therohk/million-headlines`

The full Kaggle datasets are not committed because of size and licensing. For a real-data run, create `.env` with Kaggle credentials and enable download:

```bash
cp .env.example .env
```

```text
ENABLE_KAGGLE_DOWNLOAD=true
REQUIRE_KAGGLE_DATA=true
KAGGLE_USERNAME=your_kaggle_username
KAGGLE_KEY=your_kaggle_api_key
```

Then ingest the Kaggle files:

```bash
docker compose --profile kaggle run --rm kaggle-ingest
```

For a quick smoke test against Kaggle without loading the full million-headline file, set row caps in `.env` before running ingestion:

```text
RELOAD_DATA=true
INGEST_MAX_FUNDAMENTAL_ROWS=1000
INGEST_MAX_PRICE_ROWS=5000
INGEST_MAX_NEWS_ROWS=5000
```

You can also download from Kaggle manually and place the CSVs under `data/raw`:

```text
data/raw/nyse/fundamentals.csv
data/raw/nyse/prices-split-adjusted.csv
data/raw/news/abcnews-date-text.csv
```

On startup, the API migrates the schema and ingests whichever real files are available. If `REQUIRE_KAGGLE_DATA=true`, ingestion fails unless the Kaggle datasets are downloaded or mounted. If it is false, the app can fall back to the bundled samples for offline demos.

## Agent Script

The explicit end-to-end demo script is:

```bash
./scripts/run_agent_demo.sh
```

It waits for the API, sends an agent task through the running stack, exercises the data tools, makes an LLM gateway call, persists the run, and prints the final JSON response.

The Compose `agent` service runs:

```bash
python -m agent_platform.cli run \
  --ticker AAPL \
  --task "Use fundamentals, market prices, and news headlines to summarize whether AAPL looks financially resilient."
```

Run another task against the live stack:

```bash
docker compose run --rm agent python -m agent_platform.cli run --ticker MSFT --task "Summarize MSFT using fundamentals, prices, and news."
```

## Useful Endpoints

- API health: http://localhost:8000/health
- Agent run: `POST http://localhost:8000/agent/run`
- Fundamentals tool: http://localhost:8000/tools/fundamentals/AAPL
- Price tool: http://localhost:8000/tools/prices/AAPL
- News tool: http://localhost:8000/tools/news?query=Apple
- API metrics: http://localhost:8000/metrics
- LLM gateway health: http://localhost:8100/health
- Prometheus: http://localhost:9090
- Grafana: http://localhost:3000 (`admin` / `admin`)

## Development Checks

```bash
python -m compileall app/src
docker compose config
```
