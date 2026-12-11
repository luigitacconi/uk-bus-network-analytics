# England & Wales Bus Network — Station Hubs Analytics

[![Live Dashboard](https://img.shields.io/badge/Live%20Dashboard-Streamlit%20App-7A1C3C?style=for-the-badge&logo=streamlit&logoColor=white)](https://uk-bus-network-analytics.streamlit.app)

**Live App:** https://uk-bus-network-analytics.streamlit.app

---

## What This Project Does & Why

Every day, tens of thousands of buses operate across England and Wales, and the UK Department for Transport (DfT) publishes their live GPS telemetry alongside the national stop registry as open data. In raw form, however, these feeds contain real-world anomalies (missing or corrupted coordinates, decommissioned stops, station names split across individual bays) and **have no historical memory** — each minute overwrites the previous snapshot.

This project solves both problems by running an **automated 24/7 zero-cost pipeline** that collects, cleans, and stores snapshots every 30 minutes on a 12-month rolling window, powering a **public interactive web dashboard** that anyone can explore directly in the browser with zero local setup.

![England & Wales Interactive Station Hubs Map](docs/images/map_overview.png)

---

## Core Architecture: Automated Zero-Cost Pipeline

A central goal of this project was proving that a real, continuously updating analytics pipeline can run **without paid cloud servers or always-on databases**, engineered specifically to stay within free-tier compute, storage, and memory limits:

```text
cron-job.org (every 30 min) ─► GitHub Actions (Python + DuckDB ETL) ─► Parquet Archive (GitHub) ─► Streamlit Cloud (Public URL)
```

- **Punctual 30-minute ingestion (`cron-job.org` → GitHub Actions):** rather than relying on GitHub's native best-effort cron scheduler (which frequently delays or drops hourly runs), an external free scheduler sends an exact `POST` trigger to GitHub's `workflow_dispatch` API every 30 minutes, executing **48 automated snapshots per day** in ~28 seconds each.
- **In-memory cleaning & enrichment (`Python + DuckDB`):** each run downloads and decompresses the live BODS archive in RAM, joins it against the `435,864` official NaPTAN stops, and fixes real anomalies uncovered during data auditing:
  - recovered all **`34,096` stops (`7.8%`)** missing GPS coordinates in the official registry (including entire cities such as **Norwich, Cambridge, and Peterborough**) by converting British National Grid (`OSGB36`) coordinates to global GPS (`WGS84`) → **`0` missing coordinates**;
  - consolidated fragmented bay/stand names (`Stand`, `Bay`, `Platform`) and keyed hubs on `(city, locality, station)`, eliminating cross-town coordinate collisions up to 37 km;
  - separated active in-service buses (`fresh_5m`) from vehicles parked at depots with stale GPS (`~23–24%` during daytime, `~51%` averaged across 24h) and filtered schedule arrival outliers (`[-120, +120]` min);
  - built-in resilience against source outages: 3x network retries with exponential backoff, a minimum safety threshold (`200` buses), schema checks, and atomic `.tmp.parquet` writes so existing history is never corrupted.
- **Lightweight 12-month storage (`Parquet` + monthly commit amending):** station history is partitioned into monthly ZSTD-compressed files (`history_stations/YYYY-MM.parquet`) with automatic pruning beyond 12 months. The workflow amends its consecutive monthly data commit, preventing Git history bloat and keeping every file safely under GitHub's 100 MB limit.
- **Automatic public hosting (`Streamlit Community Cloud`):** the web app reads updated Parquet files directly from the repository with bounded background caching tuned for free-tier RAM and refreshes automatically as new snapshots arrive.

**Full technical documentation:**
- **[docs/architecture.md](docs/architecture.md)** — end-to-end system design, module roles, Parquet layout, Git commit hygiene, and memory optimization.
- **[docs/methodology.md](docs/methodology.md)** — data quality audit, cleaning rules, metric definitions, sampling design, and known limitations.

---

## Exploring the App: Synchronized Map, Dashboard & 4 Charts

The interface connects **three synchronized layers**: every filter selected in the sidebar *(automatically reflected in the URL for shareable views such as `?cities=Manchester`)* or every area drawn on the map instantly recalculates every metric, table row, and chart below.

### 1. Interactive Hub Map (Starting Point)
Move seamlessly from a national view of **5,000+ active daytime hubs** down to a single local terminus:
- **6 color-coded traffic tiers** (from 1–6 buses up to 336+ buses) with dynamic clustering that expands smoothly as you zoom in.
- **KPI hover cards** on every station displaying area, street, total activity (departures/arrivals), active lines, and operators.
- **Rectangle box filter directly on the map:** draw a box around any city, transport corridor, or neighborhood and the entire page — KPIs, table, and all four charts — immediately updates to analyze **only the stations inside that selection**.

### 2. Dashboard (6 KPIs & Station Table)
Directly below the map, the collapsible **Dashboard** panel summarizes the current selection with **6 KPIs** (*Stations, Total activity, Departures, Arrivals, Max lines*, and *Not overdue (+5m)* — the share of tracked arriving buses not running >5 min past scheduled terminus arrival) alongside a **sortable station-level table**.

### 3. Four Analytical Charts (`Apache ECharts SVG`)
Four distinct, theme-aware visualizations examine the active selection from complementary angles:
- **Top 10 bus hubs** *(stacked horizontal bars)* — busiest stations split into departures and arrivals; when isolating a **single station**, it switches automatically to **Top 10 lines** serving that hub.
- **Operator market share & HHI** *(treemap)* — market share across active operators paired with the **Herfindahl-Hirschman Index (HHI)** computed across all operators in the selection, contrasting a broad national market (~260–310 active operators) against individual cities dominated by a single local operator (*Highly concentrated*).
- **Average traffic by hour of day** *(24-hour area chart)* — hourly service profile (`00h–23h`, UK local time) highlighting the peak hour with exact hover values.
- **Route type breakdown** *(donut chart)* — splits active buses between **Inter-city** (different cities ≥ 5 km apart), **Intra-city** (same city or < 5 km), and **Circular** (same hub), revealing whether an area primarily serves regional commuters or local urban transit.

![Four Synchronized Apache ECharts Visualizations](docs/images/charts_overview.png)

---

## What the Data Shows *(Initial 9-Day Window · 320 Snapshots)*

- **Half the raw feed is parked vehicles:** across 24 hours, **`~51%`** of vehicles in the official DfT feed transmit stale GPS (`15+ min` old, parked at depots or between shifts). Filtering to active `fresh_5m` buses avoids a **~2× overstatement** of the live fleet.
- **Afternoon peak demand:** service activity peaks between **`15:00` and `17:00` UK local time** (highest at **`16:00` UK**, averaging `~39.4k` active trip-ends across `~5,600` hubs).
- **National competition vs. local concentration & timeliness:** while the daytime network spans **`~310` active operators** nationally (*Competitive*, `HHI < 1,000`), major cities are heavily concentrated (e.g. **Manchester** `HHI ~3,400`, **London** `HHI ~9,500` due to `TFLO` multi-operator grouping), and **`93.6%`** of tracked arriving vehicles (`2.3M+` observations) are not running >5 min overdue past scheduled terminus arrival.

---

## Key Outcomes

- **Autonomous 24/7 operation at €0/month:** 48 snapshots/day collected and published continuously with zero manual intervention or infrastructure bills.
- **Verified data quality:** `0` missing stop coordinates across `435,864` official stops, `0` cross-town hub collisions above 1 km, and fail-safe protection against upstream feed outages.
- **Instant accessibility:** lightweight public web app shareable via a single URL, including pre-filtered city or station views.

---

## Project Structure

```text
uk-bus-network-analytics/
├── .github/workflows/update_data.yml   # Automated ingestion & monthly commit workflow
├── .streamlit/config.toml              # Claret & Slate Light/Dark theme
├── Backend/
│   ├── stop.py                         # NaPTAN loader + OSGB36 → WGS84 converter
│   ├── raw_db.py                       # BODS SIRI-VM downloader (retry + backoff) & XML parser
│   ├── clean_db.py                     # DuckDB cleaning rules, hub aggregation & Parquet writer
│   └── run.py                          # Fail-fast pipeline orchestrator
├── Frontend/
│   ├── app.py                          # Streamlit entrypoint & URL-synced sidebar filters
│   ├── data.py                         # Cached DuckDB analytical queries
│   ├── map.py                          # Folium FastMarkerCluster map, KPI tooltips & box filter
│   ├── dashboard.py                    # 6-KPI grid & station dataframe
│   └── chart.py                        # 4 Apache ECharts SVG visualizations
├── Parquet/                            # ZSTD-compressed datasets served directly to the app
├── docs/
│   ├── architecture.md                 # System design, Parquet layout & automation
│   ├── methodology.md                  # Data quality audit, metrics & limitations
│   └── images/                         # Dashboard screenshots for README
├── LICENSE                             # MIT License
└── requirements.txt
```

---

## Run Locally

```bash
git clone https://github.com/luigitacconi/uk-bus-network-analytics.git
cd uk-bus-network-analytics
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

# Launch the interactive dashboard (uses the Parquet files in the repo)
streamlit run Frontend/app.py

# Optional: fetch a fresh live snapshot from UK DfT BODS
python Backend/run.py
```

---

## Data Sources & License

- **Code License:** [MIT License](LICENSE).
- **Live Vehicle Telemetry:** UK Department for Transport — [Bus Open Data Service (BODS) SIRI-VM Bulk Archive](https://data.bus-data.dft.gov.uk/avl/download/bulk_archive) (Open Government Licence v3.0).
- **National Stop Registry:** UK Department for Transport — [NaPTAN Access Nodes](https://naptan.api.dft.gov.uk/v1/access-nodes?dataFormat=CSV) (Open Government Licence v3.0).
- **Basemap Tiles:** OpenStreetMap contributors.
