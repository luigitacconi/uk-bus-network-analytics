# England & Wales Bus Network — Station Hubs Analytics

[![Live Dashboard](https://img.shields.io/badge/Live%20Dashboard-Streamlit%20App-7A1C3C?style=for-the-badge&logo=streamlit&logoColor=white)](https://uk-bus-network-analytics.streamlit.app)

**Live App:** https://uk-bus-network-analytics.streamlit.app

An end-to-end automated data pipeline and interactive analytics application tracking bus station hubs across England and Wales. Every 30 minutes, GitHub Actions (triggered via external cron dispatch) ingests the official UK Department for Transport (DfT) **BODS SIRI-VM** live vehicle feed, enriches and cleans it against the national **NaPTAN** stop registry using in-memory **DuckDB**, writes compressed **Parquet** snapshots on a 12-month rolling window, and feeds a live **Streamlit** explorer.

---

## Key Capabilities

- **Interactive Station Hub Map (`Folium FastMarkerCluster`):** explores 5,000+ active bus hubs across England and Wales, color-coded across 6 traffic tiers with custom KPI hover cards and a **rectangle draw filter** that dynamically updates every metric, table, and chart below.
- **Synchronized Dashboard & KPI Grid:** displays active stations, total trip-end activity (departures + arrivals), max distinct lines per hub, and rolling **UK DfT On-Schedule %** (`+5 min` terminus arrival tolerance), paired with a sortable station-level table.
- **Market Structure & Network Analytics (`Apache ECharts`):**
  1. **Top 10 Bus Hubs** *(switches automatically to **Top 10 Lines** when filtering a single station)* — stacked horizontal departures/arrivals breakdown.
  2. **Operator Market Share & HHI** — proportional treemap of active operators paired with the **Herfindahl-Hirschman Index (HHI)** computed across all operators in the current geographic selection (`< 1,000` Competitive · `1,000–1,799` Moderately concentrated · `>= 1,800` Highly concentrated).
  3. **Average Traffic by Hour of Day** — unbiased hourly profile in UK local time (`Europe/London`, DST-aware).
  4. **Route Type Breakdown** — donut split separating **Inter-city**, **Intra-city**, and **Circular** routes.
- **Shareable Filtered Views:** sidebar filters (`Active buses only`, traffic tier, cities, streets, stations) are bound to URL query parameters so any filtered city or hub view can be bookmarked or shared directly.

---

## Architecture

```text
UK DfT BODS SIRI-VM (XML/ZIP)  +  NaPTAN Stops Registry (435,864 stops)
              │
              ▼  GitHub Actions (every 30 min via external cron dispatch)
    Backend/run.py  (Python + DuckDB in-memory)
              │
              ▼  Atomic ZSTD Parquet updates (1 monthly Git commit)
    Parquet/
      ├── stops_lookup.parquet               (static, OSGB36 → WGS84 recovered)
      ├── latest_buses.parquet               (latest cleaned vehicle snapshot)
      ├── history_stations/YYYY-MM.parquet   (monthly shards, 12-month rolling)
      ├── history_fleet.parquet              (city × operator hourly history)
      └── pipeline_runs.parquet              (continuous data quality audit log)
              │
              ▼
    Frontend/app.py  (Streamlit · Folium · Apache ECharts · DuckDB)
              │
              ▼
    https://uk-bus-network-analytics.streamlit.app
```

---

## Data Engineering Highlights

Full technical details, audit metrics, and methodological caveats are documented in [docs/methodology.md](docs/methodology.md).

- **Zero missing coordinates in NaPTAN:** recovered all `34,096` stops (`7.8%`) missing WGS84 latitude/longitude (including Norwich, Cambridge, and Peterborough) via vectorized **OSGB36 Easting/Northing → WGS84** Helmert conversion in [Backend/stop.py](Backend/stop.py).
- **Hub disambiguation (`0` coordinate collisions > 1 km):** keyed hubs on `(city, locality, station)` and applied a strict stand/bay/platform normalizer (`clean_stop`), eliminating cross-town merges up to 37 km while preserving real place names (*Torbay*, *Colwyn Bay*, *Bay Horse*).
- **High-resolution 30-minute sampling (48 snapshots/day):** triggered via the GitHub `workflow_dispatch` API from an external cron scheduler, eliminating native GitHub Actions cron queue drops and capturing shorter urban/rural routes alongside the 56-minute median UK trip duration.
- **Storage & Git hygiene:** monthly Parquet sharding keeps every file well under GitHub's 100 MB limit, atomic `.tmp.parquet` replacements and minimum-row safety guards protect history during feed outages, and monthly commit amending keeps Git history compact (~12 commits/year).

---

## Project Structure

```text
uk-bus-network-analytics/
├── .github/workflows/update_data.yml   # Hourly automated ingestion & monthly commit workflow
├── .streamlit/config.toml              # Claret & Slate Light/Dark editorial theme
├── Backend/
│   ├── stop.py                         # NaPTAN CSV loader + OSGB36 → WGS84 converter
│   ├── raw_db.py                       # BODS SIRI-VM downloader (retry + backoff) & XML parser
│   ├── clean_db.py                     # DuckDB cleaning rules, hub aggregation & Parquet writer
│   └── run.py                          # Pipeline orchestrator with safety guards
├── Frontend/
│   ├── app.py                          # Streamlit entrypoint & URL-synced sidebar filters
│   ├── data.py                         # Cached DuckDB analytical queries
│   ├── map.py                          # Folium FastMarkerCluster map, custom tooltips & box filter
│   ├── dashboard.py                    # KPI grid & station-level dataframe
│   └── chart.py                        # 4 theme-aware Apache ECharts analytical charts (SVG)
├── Parquet/                            # ZSTD-compressed datasets served directly to the app
├── docs/methodology.md                 # Data quality audit, cleaning rules & limitations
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

- **Live Vehicle Telemetry:** UK Department for Transport — [Bus Open Data Service (BODS) SIRI-VM Bulk Archive](https://data.bus-data.dft.gov.uk/avl/download/bulk_archive) (Open Government Licence v3.0).
- **National Stop Registry:** UK Department for Transport — [NaPTAN Access Nodes](https://naptan.api.dft.gov.uk/v1/access-nodes?dataFormat=CSV) (Open Government Licence v3.0).
- **Basemap Tiles:** OpenStreetMap contributors.
