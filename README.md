# Binge Buddy — Real-Time TV Guide Assistant

**Binge Buddy** is an AI-powered TV guide assistant built with the [Google Agent Development Kit (ADK)](https://adk.dev/) and **Gemini 3.5 Flash** on **Vertex AI**. It connects directly to the public [TVmaze REST API](https://www.tvmaze.com/api) to help users search TV shows, browse ongoing and upcoming broadcast schedules in **India Standard Time (IST)**, and explore episode guides.

The repository also includes OpenTelemetry/token-usage observability, a standalone Cloud Trace latency analyzer, Docker and Vertex AI Agent Runtime deployment configs, and optional Cloud SQL (MySQL) EPG sync utilities.

> **Disclaimer:** This project is intended for demonstration purposes only. It is not intended for use in a production environment.

---

## Features

- **Live TV Show Search** — Searches shows, series, and programs by title or keyword and returns the top 5 matches with metadata (network, genres, rating, status, premiere date, and cleaned summaries).
- **IST-Aware Live Schedule Filtering** — Converts TVmaze UTC `airstamp` timestamps to `Asia/Calcutta` (IST), computes end times from runtime (defaulting to 30 minutes), filters out programs that have already finished airing, formats 12-hour AM/PM airing windows, and caps results at 10 active/upcoming listings.
- **Episode Guide Lookup** — Retrieves up to the 20 most recent episodes for any TVmaze show ID.
- **Zero-State Greeting & Starter Prompts** — Responds warmly to greetings (e.g., *"Hi"*, *"What can you do?"*) without calling external APIs and displays starter prompts:
  - `📺 What's on TV right now?`
  - `⭐ Top movies airing tonight`
  - `🔍 Search for a TV show`
- **Structured Responses & Smart Fallbacks** — Formats listings in a consistent Markdown table (`Channel / Network | Program / Episode | Genre / Type | Airing Window / Date`) followed by **Program Highlights** and 3 dynamic **Suggested Next Queries**. If a requested show or channel is missing, it offers **Recommended Live Alternatives** instead of fabricating matches.
- **Scope & Safety Guardrails** — Strictly scoped to TV discovery; politely declines off-topic requests such as writing code/scraping scripts, homework, essays, or opinions on sensitive, political, or legal topics.
- **Observability & Trace Analysis** — Enables OpenTelemetry GenAI/Agent Engine telemetry, logs per-response token usage via an `after_model_callback`, and includes `parse_trace_metrics.py` to summarize span latencies from Cloud Trace v1 JSON exports.
- **Optional Cloud SQL EPG Pipeline** — Standalone scripts (`sync_live_epg.py` and `db_diagnostic.py`) to ingest daily TVmaze schedules into a Cloud SQL for MySQL database and audit stored listings.

---

## Architecture

```mermaid
flowchart LR
    User["User"] --> UI["ADK Web UI / Agent Runtime"]
    UI --> Agent["Binge Buddy (LlmAgent - Gemini 3.5 Flash)"]
    Agent --> Tools["Tools: search_shows, get_tv_schedule, get_show_episodes"]
    Tools --> TVmaze["TVmaze REST API"]
    Agent --> Telemetry["OpenTelemetry & Token Callback"]
    Telemetry --> Trace["Cloud Trace / Logs"]
    Trace -. "JSON export" .-> Parser["parse_trace_metrics.py"]

    TVmaze -. "optional sync" .-> Sync["sync_live_epg.py"]
    Sync -.-> SQL["Cloud SQL (MySQL: epg_db)"]
    Diag["db_diagnostic.py"] -.-> SQL
```

> **Note:** The live agent in `adk_agent/agent.py` queries the TVmaze API directly and does **not** require Cloud SQL to run.

---

## Tech Stack

- **Language:** Python 3.11+
- **Agent Framework:** Google ADK (`google-adk`)
- **LLM & Platform:** Gemini (`gemini-3.5-flash`) on Google Cloud Vertex AI (`google-cloud-aiplatform`)
- **Data Source:** [TVmaze REST API](https://api.tvmaze.com) (no API key required)
- **Observability:** OpenTelemetry (`opentelemetry-instrumentation-google-genai`, `opentelemetry-instrumentation-vertexai`, `opentelemetry-exporter-otlp-proto-http`), Google Cloud Trace
- **Deployment:** Docker, Google Cloud Run, Vertex AI Agent Runtime (`agents-cli`)
- **Optional Storage:** Google Cloud SQL for MySQL (`cloud-sql-python-connector`, `pymysql`)

---

## Project Structure

```text
.
├── adk_agent/
│   ├── __init__.py            # Exposes root_agent for ADK discovery
│   ├── agent.py               # Binge Buddy agent, TVmaze tools, prompt & telemetry callback
│   └── requirements.txt       # Agent package dependencies (for Agent Runtime builds)
├── agents-cli-manifest.yaml   # agents-cli configuration (target: agent_runtime, asia-south1)
├── parse_trace_metrics.py     # CLI tool to compute avg/p50/p95/max latencies from Cloud Trace JSON
├── sync_live_epg.py           # Optional: syncs daily TVmaze schedule into Cloud SQL (MySQL)
├── db_diagnostic.py           # Optional: audits Cloud SQL EPG tables and live-overlap timestamps
├── Dockerfile                 # Production container running the ADK Web UI (Python 3.11-slim)
├── requirements.txt           # Core Python dependencies
├── .env.example               # Template for environment variables
├── .dockerignore
└── .gitignore
```

---

## Prerequisites

- **Python 3.11+**
- A **Google Cloud project** with the **Vertex AI API** enabled
- **Google Cloud SDK (`gcloud`)** installed and authenticated (for local Application Default Credentials and GCP deployments)
- *(Optional)* **Docker** for containerized runs
- *(Optional)* **`google-agents-cli`** (`agents-cli`) for deploying to Vertex AI Agent Runtime

---

## Getting Started

### 1. Clone the repository

```bash
git clone https://github.com/Gaurvi02/Binge-buddy.git
cd binge-buddy
```

### 2. Create a virtual environment and install dependencies

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure environment variables

Copy the example file and fill in your Google Cloud project details:

```bash
cp .env.example .env
```

### 4. Authenticate with Google Cloud

```bash
gcloud auth application-default login
gcloud config set project YOUR_GCP_PROJECT_ID
```

### 5. Run locally

**Option A — Interactive ADK Web UI (recommended):**

```bash
adk web --host 0.0.0.0 --port 8080 --no_use_local_storage .
```

Open `http://localhost:8080` in your browser and select `adk_agent`.

**Option B — Quick CLI smoke test:**

```bash
python adk_agent/agent.py
```

This runs a single sample query (*"What TV shows are airing today?"*) through `InMemoryRunner` and prints the response along with token usage telemetry.

---

## Environment Variables

| Variable | Required | Default / Example | Description |
| :--- | :---: | :--- | :--- |
| `GCP_PROJECT_ID` | Yes | `your-gcp-project-id` | Google Cloud project ID (mapped to `GOOGLE_CLOUD_PROJECT`). |
| `GCP_LOCATION` | No | `global` | Vertex AI endpoint location (mapped to `GOOGLE_CLOUD_LOCATION`). |
| `GCP_REGION` | No | `asia-south1` | Google Cloud region for regional resources/deployments. |
| `GOOGLE_APPLICATION_CREDENTIALS` | No | *(unset)* | Path to a service account JSON key. Leave unset when using ADC or running on GCP. |
| `PORT` | No | `8080` | Port used by the ADK Web server in Docker / Cloud Run. |
| `GCP_SQL_INSTANCE_NAME` | Optional* | `your-sql-instance` | Cloud SQL instance name. |
| `GCP_SQL_CONNECTION_NAME` | Optional* | `project:region:instance` | Cloud SQL instance connection name. |
| `GCP_SQL_DB` | Optional* | `epg_db` | Cloud SQL MySQL database name. |
| `GCP_SQL_USER` | Optional* | `your-db-user` | Cloud SQL MySQL username. |
| `GCP_SQL_PASSWORD` | Optional* | — | Cloud SQL MySQL password. |

*\*Only required when running `sync_live_epg.py` or `db_diagnostic.py`.*

---

## Agent Tools

| Tool | Parameters | Behavior |
| :--- | :--- | :--- |
| `search_shows` | `query: str` | Calls `GET /search/shows?q=<query>` and returns the top 5 matching shows with stripped-HTML summaries. |
| `get_tv_schedule` | `date: str = None`, `country: str = "US"` | Calls `GET /schedule`, defaults `date` to today (IST), converts `airstamp` to IST, skips shows where `end_ist < now_ist`, and returns up to 10 ongoing/upcoming programs. |
| `get_show_episodes` | `show_id: int` | Calls `GET /shows/<show_id>/episodes` and returns up to the 20 most recent episodes. |

### Example Prompts

- `Hi` / `What can you do?`
- `What's on TV right now?`
- `Search for Breaking Bad`
- `Show episodes of Game of Thrones`
- `What's airing in GB today?`

---

## Observability & Trace Metrics

### Built-in Telemetry

On import, `adk_agent/agent.py` configures Vertex AI and OpenTelemetry environment flags:

- `GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY=true`
- `OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED=true`
- `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=SPAN_AND_EVENT`
- `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`
- `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=true`

In addition, `log_token_telemetry` (registered as `after_model_callback`) logs prompt, candidate, and total token counts after every model call.

> **Privacy note:** Because message-content capture is enabled (`SPAN_AND_EVENT` and `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=true`), prompts and responses are recorded in spans and events. Adjust these settings to `NO_CONTENT` / `false` before handling sensitive user input in production.

### Analyzing Cloud Trace Exports

`parse_trace_metrics.py` uses only the Python standard library to summarize per-span latency (`Count`, `Avg`, `p50`, `p95`, `Max` in milliseconds, sorted by `p95` descending) from a local **Google Cloud Trace v1** JSON export:

```bash
python parse_trace_metrics.py path/to/trace_export.json
```

Supported JSON shapes:
- Single trace object: `{"traceId": "...", "spans": [...]}`
- `ListTraces` response: `{"traces": [{"traceId": "...", "spans": [...]}]}`
- Array of trace objects: `[{"traceId": "...", "spans": [...]}]`

---

## Optional: Cloud SQL EPG Utilities

If you want to mirror daily TVmaze schedules into a Cloud SQL for MySQL database (`channels` and `programs` tables), install the extra database dependencies (not included in `requirements.txt` since the live agent does not need them):

```bash
pip install cloud-sql-python-connector pymysql
```

Run the daily sync pipeline (replaces rows in `programs` with today's UTC schedule and prints an audit report):

```bash
python sync_live_epg.py
```

Verify connectivity, stored dates, sample timestamps, and live-overlap counts:

```bash
python db_diagnostic.py
```

---

## Deployment

### Docker (Local)

```bash
docker build -t binge-buddy .
docker run --rm -p 8080:8080 \
  -e GCP_PROJECT_ID=YOUR_GCP_PROJECT_ID \
  -e GCP_LOCATION=global \
  -v "$HOME/.config/gcloud/application_default_credentials.json:/tmp/adc.json:ro" \
  -e GOOGLE_APPLICATION_CREDENTIALS=/tmp/adc.json \
  binge-buddy
```

### Google Cloud Run

```bash
gcloud run deploy binge-buddy \
  --source . \
  --region asia-south1 \
  --set-env-vars "GCP_PROJECT_ID=YOUR_GCP_PROJECT_ID,GCP_LOCATION=global"
```

Ensure the Cloud Run service account has permission to call Vertex AI (e.g., `roles/aiplatform.user`) and, if exporting telemetry, `roles/cloudtrace.agent` and `roles/logging.logWriter`.

### Vertex AI Agent Runtime (`agents-cli`)

This project includes `agents-cli-manifest.yaml` configured for `deployment_target: agent_runtime` in `asia-south1`:

```bash
agents-cli deploy
```

---

## Known Limitations

- **Default schedule region:** `get_tv_schedule` defaults to `country="US"` unless another 2-letter ISO country code is requested, and TVmaze coverage for regional channels (e.g., some Indian broadcast networks) may be limited.
- **Schedule cap:** `get_tv_schedule` returns the first 10 ongoing/upcoming listings to keep LLM context and latency low.
- **Ephemeral sessions:** Local runs use `InMemoryRunner` or `--no_use_local_storage`, and `agents-cli-manifest.yaml` sets `session_type: none`, so conversation history does not persist across restarts.
- **No automated test suite yet:** Unit and evaluation tests are not currently included in the repository.

---

## Terms of Service & Acknowledgements

- Built with [Google Agent Development Kit (ADK)](https://adk.dev/) and [Google Cloud Vertex AI](https://cloud.google.com/vertex-ai). Use of Google Cloud services is subject to the [Google Cloud Terms of Service](https://cloud.google.com/terms) and [Service Specific Terms](https://cloud.google.com/terms/service-terms).
- Television schedule and show metadata are provided at runtime by the [TVmaze API](https://www.tvmaze.com/api) (data licensed under CC BY-SA 4.0; see TVmaze's API page for terms and attribution requirements).

---

