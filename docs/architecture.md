# Pipeline Architecture

## 1. Goal

Build a complete analytics system — automated ingestion, data cleaning, 12-month rolling history, and a public interactive web dashboard — that runs **autonomously 24/7 at zero cost (€0/month)**, with no dedicated servers or paid databases, while staying safely within the storage, compute, and RAM limits of free tiers.

---

## 2. End-to-End Flow

```text
[1. cron-job.org]  ── POST every 30 min (workflow_dispatch) ──►  [2. GitHub Actions]
                                                                         │
                                                         Python + DuckDB ETL (~28s)
                                                         UK DfT BODS + NaPTAN
                                                                         │
                                                         1 commit/month (--amend)
                                                                         ▼
[4. Streamlit Cloud] ◄── Parquet Reads + RAM Cache ── [3. Git-Backed Parquet Storage]
   (Public Web App)                                      4 ZSTD-compressed datasets
```

---

## 3. Core Components & Design Choices

| Component | Role | Why This Choice |
| :--- | :--- | :--- |
| **cron-job.org** | External scheduler firing every 30 min (`POST` to GitHub's `workflow_dispatch` API) | Native GitHub Actions `schedule` crons are best-effort (30–60 min delays, silently dropped runs, and scheduler desyncs after `--amend`). An external trigger delivers **48 exact runs/day** for free. |
| **GitHub Actions** | Serverless ETL runner (`ubuntu-latest`, ~28s/run) | Free and unlimited on public repositories; minimal pinned dependencies (`duckdb==2.0.1`, `pandas>=2.2.0`), zero servers to maintain. |
| **Git-Backed Parquet Storage** | ZSTD-compressed datasets on a 12-month rolling window | Avoids paying for an always-on cloud database. In-memory DuckDB queries Parquet files directly via SQL on demand. |
| **Streamlit Community Cloud** | Public interactive BI web app at a fixed URL | Free unlimited hosting for public repositories (~1 GB RAM). Serves fresh Parquet updates automatically after each push with zero local setup for visitors. |

---

## 4. Step-by-Step ETL Pipeline (`Backend/`)

| Module | Stage | What It Does | Built-in Safeguards |
| :--- | :--- | :--- | :--- |
| [Backend/stop.py](../Backend/stop.py) | Reference | Reads NaPTAN (`Stops.csv` locally or from the official URL), converts all `34,096` missing coordinates from OSGB36 to WGS84, cleans street names, and writes `stops_lookup.parquet`. | Runs only when `stops_lookup.parquet` is missing (static reference table). |
| [Backend/raw_db.py](../Backend/raw_db.py) | **Extract** | Downloads the SIRI-VM ZIP archive from UK DfT BODS, decompresses it **in RAM** (`io.BytesIO`, no temporary files on disk), and parses the XML into a DataFrame. | `timeout=45s` + **3 attempts with exponential backoff** (`5s`, `15s`) to absorb brief network hiccups. |
| [Backend/clean_db.py](../Backend/clean_db.py) | **Transform & Load** | Cleans records in in-memory DuckDB, aggregates station-hub metrics on `(city, locality, station)`, prunes monthly shards older than 365 days, and writes Parquet files. | `MIN_EXPECTED_BUSES = 200` guardrail (blocks empty/broken feeds without aborting quiet 03:00 AM or holiday runs); column schema verification; **atomic writes** via `.tmp.parquet` replaced only upon completion (zero corruption on crash). |
| [Backend/run.py](../Backend/run.py) | Orchestrator | Executes all stages sequentially, logging `[OK]`/`[ERROR]` per step. | **Fail-fast:** halts immediately on the first error, preventing partial writes and preserving existing history. |

---

## 5. Parquet Storage Layout & Space Management

GitHub enforces a strict **100 MB per-file limit** and recommends keeping repositories compact (< 1 GB). Data is split across four purpose-built datasets:

| File | Contents | Update Pattern | Retention | Estimated Size |
| :--- | :--- | :--- | :--- | :--- |
| `stops_lookup.parquet` | `435,864` official UK NaPTAN stops | Static | — | ~8 MB (fixed) |
| `latest_buses.parquet` | Individual cleaned vehicles from the latest snapshot | Overwritten every 30 min | Latest snapshot | ~1.3 MB (fixed) |
| `history_stations/YYYY-MM.parquet` | Station-level history per `(city, locality, station)` (departures, arrivals, lines, operators, punctuality) | **Monthly shards** + automatic pruning > 12 months | 365 days (max 12–13 files) | ~40–50 MB/month (~500–600 MB/year) |
| `pipeline_runs.parquet` | Audit log of every run (raw, clean, excluded rows, outliers) | Append | Continuous | < 1 MB/year |

**Why monthly sharding + automatic pruning:** partitioning `history_stations` by UTC month (`YYYY-MM.parquet`), sorting by `(city, locality, station, snapshot_ts)`, and using compact integer types (`SMALLINT`/`INTEGER`) maximizes ZSTD compression, keeps every file well below 100 MB, and bounds total repository size by automatically pruning monthly shards beyond 365 days.

---

## 6. Git Commit Hygiene ([update_data.yml](../.github/workflows/update_data.yml))

- **Monthly commit amending (`--amend` + `--force-with-lease`):** 48 binary commits per day would generate ~17,500 commits per year, inflating `.git` history past GitHub limits. Instead, whenever the latest commit is already the current month's data commit (`chore: update bus data snapshot (YYYY-MM)`), the workflow amends it in place — keeping consecutive data runs collapsed into a single commit per month (a manual mid-month code push starts a new amendable commit cleanly).
- **Collision protection:** `concurrency: cancel-in-progress: false` prevents overlapping runs; `--force-with-lease` prevents overwriting manually pushed code commits.

---

## 7. Frontend & Memory Optimization (`Frontend/`)

Streamlit Community Cloud provides ~1 GB of shared RAM; the application uses bounded caching and lightweight rendering to stay responsive:

| Module | Responsibility | Optimization Choice |
| :--- | :--- | :--- |
| [Frontend/data.py](../Frontend/data.py) | DuckDB SQL queries over Parquet | `@st.cache_data(ttl="5m", refresh_mode="background")` with `max_entries=10` on `load_latest_stations` and `max_entries=100` on analytical queries: bounds RAM growth and refreshes expired cache entries in the background without blocking visitors. |
| [Frontend/map.py](../Frontend/map.py) | Interactive map + box selection | `FastMarkerCluster` (~85 ms for 5,000+ hubs) on OpenStreetMap; `returned_objects=["all_drawings"]` eliminates reruns during pan/zoom. |
| [Frontend/dashboard.py](../Frontend/dashboard.py) | 6 KPIs in `st.grid` + station table | Conditional expander (`on_change="rerun"` + `if exp.open:`) avoids sending the full station dataframe to the browser while collapsed. |
| [Frontend/chart.py](../Frontend/chart.py) | 4 charts (Bar, Treemap, Area, Donut) | Native **Apache ECharts SVG** (`st.echarts_chart`): sharp vector rendering, responsive tooltips, and automatic Light/Dark mode support. |
| [Frontend/app.py](../Frontend/app.py) + [config.toml](../.streamlit/config.toml) | Layout, Claret & Slate theme, sidebar filters | URL-bound filters (`bind="query-params"`) enable directly shareable filtered views (e.g. `?cities=Manchester`). |
