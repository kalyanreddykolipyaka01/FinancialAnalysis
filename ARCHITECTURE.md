# Architecture

This project is a local agent platform for financial analysis. It ingests market fundamentals, price history, and news headlines, exposes those datasets as API tools, sends a grounded prompt through an LLM gateway, and stores the final agent run for auditability.

The default configuration is designed to run without secrets or internet access. It uses bundled sample data and a deterministic stub LLM provider. Real Kaggle data and OpenAI calls can be enabled through environment variables.

## High-Level Components

The Docker Compose stack contains these services:

- `postgres`: Durable storage for fundamentals, prices, news headlines, and agent run records.
- `redis`: Placeholder runtime store for future queues, locks, rate limits, and shared state.
- `api`: Main FastAPI service. It exposes health checks, metrics, data tools, and the `/agent/run` endpoint.
- `llm-gateway`: FastAPI service that isolates LLM provider calls from the agent logic.
- `agent`: One-shot demo runner that submits a sample financial analysis task.
- `kaggle-ingest`: Optional profile service for downloading and loading Kaggle datasets.
- `prometheus`: Scrapes metrics from the API and LLM gateway.
- `grafana`: Provides a local dashboarding surface backed by Prometheus.

```text
User / CLI / Demo Agent
        |
        v
      API  <---------------------+
        |                        |
        | data tools             | /complete
        v                        v
    Postgres              LLM Gateway
        ^                        |
        |                        v
   Ingestion Jobs          Stub or OpenAI

Prometheus scrapes API and LLM Gateway metrics.
Grafana reads from Prometheus.
```

## Request Flow

The main agent endpoint is:

```text
POST /agent/run
```

A request contains a task, an optional ticker, and an optional news query:

```json
{
  "ticker": "AAPL",
  "task": "Use fundamentals, prices, and news to summarize whether AAPL looks financially resilient."
}
```

The flow is:

1. The API receives the task and validates it with Pydantic models.
2. The agent selects a ticker from the request or infers one from the task text.
3. The agent queries Postgres through three tools:
   - `get_fundamentals`
   - `get_price_history`
   - `search_news`
4. The agent builds a prompt containing only the retrieved tool payload.
5. The prompt is sent to the LLM gateway.
6. The gateway uses either:
   - `stub`, the default deterministic local provider
   - `openai`, when configured with an API key
7. The agent stores the run in Postgres, including:
   - task
   - ticker
   - tool payload
   - LLM provider
   - answer
8. The API returns the answer and evidence payload to the caller.

## Data Architecture

Postgres stores four main tables:

- `fundamentals`: Company financial fundamentals by ticker and reporting period.
- `market_prices`: Historical price and volume records by ticker and trade date.
- `news_headlines`: News headlines with a generated full-text search vector.
- `agent_runs`: Audit records for completed agent runs.

The schema uses primary keys, uniqueness constraints, and indexes so ingestion can be rerun safely and queries stay efficient.

The API can ingest data from:

- bundled sample CSVs in `app/sample_data`
- manually downloaded CSVs mounted under `data/raw`
- Kaggle datasets through the optional `kaggle-ingest` service

For local development, the API migrates the schema and loads available data during startup. For production, migrations and ingestion should be separate release or data pipeline jobs.

## LLM Gateway

The agent does not call OpenAI directly. It calls the internal `llm-gateway` service.

This boundary is important because it gives one place to control:

- provider selection
- model configuration
- request timeouts
- provider health checks
- metrics
- future retries and fallback routing
- future policy checks and spend controls

In the default local run, `LLM_PROVIDER=stub`, so no external model call happens. To use OpenAI, set:

```text
LLM_PROVIDER=openai
AGENT_OPENAI_API_KEY=...
OPENAI_MODEL=...
```

## Reliability

The project includes several reliability-oriented choices:

- Compose health checks verify service readiness.
- Dependent services wait for healthy dependencies before starting.
- The API waits for Postgres before serving.
- Postgres provides durable storage.
- Ingestion uses stable keys and upsert behavior.
- Tool queries use bounded limits to avoid accidentally large responses.
- External calls use configurable request timeouts.
- Agent runs are persisted for later inspection.

These are good foundations, but the project is not fully production-ready yet. A production deployment should add:

- asynchronous job queues for agent runs
- retries with backoff
- cancellation and dead-letter handling
- idempotency keys for submitted tasks
- managed database backups and restore testing
- separate migration and ingestion jobs
- horizontal scaling behind a load balancer

## Observability

The API and LLM gateway expose Prometheus metrics at:

```text
/metrics
```

The stack tracks:

- API request counts
- API request latency
- tool call counts
- agent run success and error counts
- LLM gateway request counts
- LLM gateway latency

Both services also emit structured JSON logs. This makes the logs easier to search and aggregate in systems such as Loki, ELK, CloudWatch, or Datadog.

Local observability endpoints:

```text
API metrics:          http://localhost:8000/metrics
LLM gateway metrics:  http://localhost:8100/metrics
Prometheus:           http://localhost:9090
Grafana:              http://localhost:3000
```

For production, the next observability improvements should be:

- OpenTelemetry tracing across API, tools, database, and LLM gateway
- request IDs or correlation IDs in every log line
- Grafana dashboards for run success rate, latency, and provider errors
- alerts for failed ingestion, stale data, high error rates, and high LLM latency
- token usage and cost metrics for real LLM calls

## Safety

The current safety controls are intentionally simple but useful:

- The default LLM provider is a local stub, so local runs do not require secrets.
- The LLM gateway isolates external model access.
- OpenAI requests require explicit configuration.
- API inputs are validated with Pydantic.
- SQL queries use parameterized statements.
- Tool result sizes are capped.
- The system prompt tells the model to use only supplied tool results.
- The agent response includes the supporting tool payload.
- Runs are stored for auditability.

The project should not be exposed directly to the public internet as-is. Production safety work should include:

- user authentication
- service-to-service authentication
- authorization and RBAC
- managed secret storage
- TLS termination
- rate limits
- request body size limits
- model allowlists
- budget limits
- prompt and response policy checks
- controls around logging sensitive prompts or outputs

## Production Readiness Summary

This project is production-aware, not production-complete.

It already demonstrates the right architectural direction:

- separate API and LLM gateway
- durable operational storage
- auditable agent runs
- bounded data tools
- health checks
- metrics
- structured logs
- repeatable local deployment

Before running it in a real production environment, the most important changes are:

1. Add authentication and authorization.
2. Move secrets to a managed secret store.
3. Move ingestion and migrations out of API startup.
4. Run agent tasks asynchronously through a queue.
5. Add retries, cancellation, and dead-letter handling.
6. Add tracing, dashboards, and alerts.
7. Add rate limiting and request size controls.
8. Add LLM policy, model, and budget controls.
9. Deploy behind TLS using managed infrastructure.
10. Add backup, restore, and disaster recovery procedures.

## Local Run Commands

Start the full stack:

```bash
docker compose up --build
```

Run an agent task:

```bash
curl -X POST http://localhost:8000/agent/run \
  -H "Content-Type: application/json" \
  -d '{
    "ticker": "AAPL",
    "task": "Use fundamentals, prices, and news to summarize whether AAPL looks financially resilient."
  }'
```

Stop the stack:

```bash
docker compose down
```

