# Decisions

## What is included

This project implements a small but coherent agent platform:

- `docker-compose.yml` starts Postgres, Redis, an API service, an LLM gateway, Prometheus, Grafana, and a one-shot agent runner.
- Postgres stores NYSE fundamentals, NYSE price history, news headlines, and agent run records.
- The API exposes data tools for fundamentals, prices, and news search, plus `/agent/run`.
- The agent retrieves data through those tools, sends a compact prompt to the LLM gateway, stores the run, and returns the answer plus the tool payload.
- A dedicated `kaggle-ingest` Compose service downloads and loads `dgawlik/nyse` and `therohk/million-headlines`. It fails hard when `REQUIRE_KAGGLE_DATA=true` and Kaggle access is unavailable.
- The LLM gateway isolates model-provider concerns. It supports OpenAI when `LLM_PROVIDER=openai` and `AGENT_OPENAI_API_KEY` are set. The default deterministic stub keeps the Compose demo runnable offline.
- Prometheus metrics cover HTTP requests, tool calls, agent runs, and LLM gateway calls. Services also expose health checks and structured JSON logs.

## What is intentionally left out

- Full Kaggle data is not committed. The datasets are large and should not be stored directly in this repo. The loader supports mounted CSVs and Kaggle download through credentials.
- There is no vector database. The required tools are structured fundamentals, time-series prices, and headline lookup; Postgres full-text search is enough for this assignment and keeps operations simple.
- Redis is included but not deeply used. In a production version it would back queues, rate limits, run locks, and idempotency keys.
- The default LLM provider is a stub. This is only to make the platform demonstrable without secrets or network. A real evaluation run should set `LLM_PROVIDER=openai`.
- Authentication and authorization are not implemented. Local Compose keeps the platform easy to inspect, but production would need service auth, user auth, request signing, and secret management.

## Tradeoffs considered

### Postgres instead of object storage plus lakehouse

For this take-home, Postgres gives a single durable store, simple SQL tools, indexes, transactions, and easy local operation. A larger platform would keep raw files in object storage, ingest through a data pipeline, and publish curated tables to a warehouse or lakehouse.

### Full-text search instead of embeddings

News headline lookup is implemented with Postgres `tsvector` and `plainto_tsquery`. That is deterministic, cheap, and explainable. Embeddings would improve semantic retrieval, but they add model lifecycle, index rebuilds, and drift concerns that are not necessary for the core requirement.

### LLM gateway abstraction

The agent never calls OpenAI directly. It calls a gateway. This centralizes retries, provider selection, logging, policy checks, spend controls, and future model routing. The tradeoff is one more service to operate.

### Startup ingestion

The API service performs schema migration and ingestion at startup for the local demo. A separate `kaggle-ingest` service handles real Kaggle loads so production-like data movement is explicit and rerunnable. In production, migrations and ingestion should be separate jobs with explicit release gates, backfills, monitoring, and rollback plans.

## Reliability and safety choices

- Compose health checks gate dependent services.
- The database schema uses primary keys and `ON CONFLICT` upserts for idempotent ingestion.
- The agent persists tool payloads and model answers for auditability.
- The LLM prompt instructs the model to use only tool results and call out missing data.
- API parameters cap result sizes to reduce accidental expensive queries.
- Structured logs and Prometheus metrics provide basic observability.

## How this evolves toward production

- Move ingestion into orchestrated jobs, for example Airflow, Dagster, or Kubernetes CronJobs.
- Store raw Kaggle files and future feeds in object storage with content-addressed versions.
- Add data validation using Great Expectations, Pandera, or dbt tests.
- Split API, worker, and scheduler roles. Long-running agent tasks should be asynchronous jobs, not request-thread work.
- Add a queue for agent runs, retries, timeouts, cancellation, and dead-letter handling.
- Add model-policy enforcement in the LLM gateway: PII checks, prompt/response logging controls, model allowlists, budget limits, and fallback routing.
- Add service-to-service auth, user auth, RBAC, and secrets from a managed secret store.
- Add tracing with OpenTelemetry so a single run can be followed across API, tools, database, and LLM calls.
- Add dashboards and alerts for ingestion freshness, tool latency, LLM errors, token spend, run success rate, and queue depth.

## Deployment at scale

For a scaled deployment, I would run the API, LLM gateway, workers, and ingestion jobs on Kubernetes or ECS. Postgres would be managed, with read replicas for tool-heavy traffic. Raw and processed data would live in object storage and a warehouse/lakehouse, with Postgres holding operational metadata and hot indexes. Agent runs would be queue-driven and idempotent, using distributed locks and explicit run state transitions. Prometheus/OpenTelemetry would feed dashboards and alerts, and model traffic would flow through the LLM gateway for consistent policy, routing, and cost control.
