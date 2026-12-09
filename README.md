# NetGuard - Network Anomaly Detection Platform

Defensive, lab-only platform: imports PCAP and flow files, processes them as a stream,
detects and classifies anomalies (rules + statistical method), stores results, and shows them in an API and dashboard.
**No real networks, no real attacks, no production data.**

> Status: week 9 (final presentation, 2026-12-09). PCAP and flow files, also the CIC-IDS2017 dataset converted to our
> flow format, go through the importer into the stream processor. It keeps 1, 10 and 60 s windows per source and runs
> four detection rules and a z-score method; flows, detections and alerts are stored. The API has login with two roles
> and rate limits, detections, flows, alerts, the dashboard summary and time series and the detection configuration.
> The dashboard has the overview, alerts with details and acknowledge, history, flows and settings. Test results and
> what is still open: [test report](Docs/TestReport/README.md), section 6.

## Architecture

![NetGuard system overview](Docs/ArchitectureDocument/diagrams/system_overview.svg)

Flows are keyed by source IP, so all flows of one source reach the same processor instance and the processor can be
scaled (NFR03). Diagram source: [system_overview.puml](Docs/ArchitectureDocument/diagrams/system_overview.puml).

| Component | Tech | Port |
|---|---|---|
| Broker | Redpanda (Kafka API) | 19092 |
| DB | PostgreSQL 16 + TimescaleDB | 5432 |
| API | FastAPI | 8000 |
| Dashboard | React + nginx | 3000 |
| Broker UI (optional) | Redpanda Console | 8081 |

All ports are published on `127.0.0.1` only, so the DB and broker (no real auth in dev) are not reachable from your network.

## Requirements

- Docker Desktop (or Docker Engine) with Compose v2, **at least 6 GB RAM** given to Docker
- Python 3.12 for running tests locally (same version as CI and the containers)
- `make` is optional. On Windows: `winget install ezwinports.make` and use Git Bash, or run the commands below directly.

## Run it (NFR05 - one procedure)

```bash
cp .env.example .env      # edit passwords if you like
docker compose up -d --build
make import FILE=data/pcap/sample.pcap   # sample capture with a port scan
```

Windows PowerShell, without make:

```powershell
Copy-Item .env.example .env
docker compose up -d --build
docker compose --profile import run --rm -e FLOW_FILE=/app/data/pcap/sample.pcap importer
```

Create the first dashboard user once per DB volume (asks for a username and a password of 12+ characters):

```bash
docker compose exec api python -m app.infrastructure.bootstrap_admin
```

Open http://localhost:3000 and sign in - the port scan from the sample capture shows up within a few seconds.
`make import` without `FILE` imports `data/flows/sample.csv`; any file under `data/` works the same way.
Dashboard development: [services/dashboard/README.md](services/dashboard/README.md).
API docs: http://localhost:8000/docs. Broker UI: `docker compose --profile debug up -d`, then http://localhost:8081.

Stop: `make down`. Wipe all data: `make reset` (`docker compose down -v`).

## Configuration

| File | What |
|---|---|
| `.env` | Credentials, log level, load generator rate. Never committed. |
| `config/detection.yaml` | Windows (1/10/60 s), rule thresholds, statistical method parameters, which detections become alerts ([design](Docs/ArchitectureDocument/detection/README.md)) |
| `libs/common/.../schemas/*.json` | Message contracts |

## Tests

What we test, how and when is described in the [test plan](Docs/TestPlan/README.md).

```bash
make setup                 # venv + dev tools
make test                  # unit + API integration tests (Docker database starts automatically)
make test-unit             # unit tests only (no Docker needed)
make test-int              # API integration tests with a disposable Docker database
make up && make test-stack # smoke tests against the full running stack
make coverage              # unit tests + coverage report
make lint                  # ruff lint + format check, same as CI
```

For `make test-stack`, set `API_ACCESS_TOKEN` to a valid access token obtained
from the running API login endpoint.

Without make (activate the venv first: `.venv\Scripts\Activate.ps1` on Windows, `source .venv/bin/activate` elsewhere):

```bash
python -m venv .venv
pip install -e "libs/common[kafka]" -r requirements-dev.txt
pytest                     # unit + API integration tests; Docker Desktop must be running
pytest -m "not integration" # unit tests only, without Docker
pytest -m stack            # full-stack smoke tests; stack must be running
ruff check . && ruff format --check .
```

CI (GitHub Actions) runs lint, unit tests with coverage, a secrets scan, API integration tests with their own
disposable TimescaleDB, and full-stack smoke tests on every PR. Test cases run sequentially.
The API test database starts once per session, is cleared before and after each test, and is removed at the end.
See [API test structure and seeds](services/api/tests/README.md) for adding new tests.

## Demo commands

| Requirement | Command |
|---|---|
| NFR01/NFR02 throughput and latency | `make baseline`: 100, 1,000 and 5,000 flows/s, measures lag, lost flows, detection latency and CPU per container ([results](Docs/TestReport/README.md)). `make perf` only generates the 5,000 flows/s load |
| NFR03 scaling | `make scale` (3 processor instances) |
| NFR04 resilience | `make kill-one` while `make load` runs - detections keep coming. The killed container stays down (`docker kill` counts as a manual stop); the others take over its partitions within ~10 s. |
| F15 traceability | copy a `trace_id` from a detection, `make trace ID=<id>` |

## Troubleshooting

- **DB container gets recreated "for no reason" (Windows).** Compose turns `./db/init` into an absolute path, and
  `d:\netguard` vs `D:\netguard` counts as a different config. VS Code terminals often use the lowercase drive letter,
  PowerShell the uppercase one. Stick to one terminal, or use `make scale` (it only touches the processor).
- **Port already in use** (5432, 8000, 3000): something else is running on that port, e.g. a local PostgreSQL.
  Stop it or change the left side of the port mapping in `docker-compose.yml`.

## Docs

- [Vision Document](Docs/VisionDoccument/README.md) - requirements F01-F17, NFR01-NFR11
- Architecture Document: [data ingestion and the flow model](Docs/ArchitectureDocument/README.md),
  [dashboard](Docs/ArchitectureDocument/dashboard/README.md),
  [detection engine and alerts](Docs/ArchitectureDocument/detection/README.md),
  [deployment, CI/CD and testing](Docs/ArchitectureDocument/deployment/README.md)
- [Domain Data Model](Docs/ArchitectureDocument/DomainDataModel/README.md) and [Database Schema](Docs/ArchitectureDocument/DatabaseSchema/README.md)
- [Data Access and Management API](Docs/ManagementAPI/README.md) - API, authentication, endpoints
- [Test Plan](Docs/TestPlan/README.md) and [Test Report](Docs/TestReport/README.md)
- [Work Schedule](Docs/WorkSchedule/README.md) - plan per week and team member
- [Team conventions](Docs/CONVENTIONS.md) - topics, schemas, trace IDs, branching, definition of done
