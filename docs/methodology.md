# Methodology, Data Quality Audit & Limitations

This document records the empirical findings from auditing the official UK bus telemetry feeds, the cleaning and aggregation rules implemented in the pipeline, and the methodological boundaries to keep in mind when interpreting the dashboard.

---

## 1. Data Sources & Geographic Scope

| Source | Content | Update Cadence | Role in Pipeline |
| :--- | :--- | :--- | :--- |
| **UK DfT BODS SIRI-VM** (`bulk_archive`) | Live vehicle positions, operator code, line name, origin/destination stop codes, aimed departure/arrival timestamps | Real-time feed, sampled hourly | Primary telemetry input ([Backend/raw_db.py](../Backend/raw_db.py)) |
| **UK DfT NaPTAN** (`Stops.csv`) | `435,864` official UK public transport stops (`388,184` active, `47,679` inactive, `1` pending) | Periodic national reference | Geocoding, city/locality hierarchy, street names ([Backend/stop.py](../Backend/stop.py)) |

### Why England & Wales?
Publishing live AVL data to BODS is legally mandated under the **Bus Services Act 2017** for England (with strong coverage into Wales), whereas Scotland is not legally required to publish to BODS (Glasgow, Dundee, and Inverness are absent, while a single operator in Aberdeen publishes voluntarily). Raw feeds also occasionally include cross-border buses in Dublin, Ireland (`26` vehicles observed in audit snapshots).

To guarantee consistent national coverage, both Backend and Frontend enforce identical England & Wales bounding coordinates:
- `latitude BETWEEN 49.8 AND 55.82` (Cornwall to Berwick-upon-Tweed)
- `longitude BETWEEN -5.8 AND 1.85`

---

## 2. Empirical Data Quality Audit & Cleaning Rules

Audit baseline measured on raw BODS SIRI-VM snapshots (`~28,300` vehicles per pull; `100%` unique on `(operator_ref, vehicle_ref)`, `0` join fan-out against NaPTAN `ATCOCode`).

### 2.1 Hard Exclusions (~0.2% of raw rows)
Records with objectively invalid attributes that cannot be reliably repaired are excluded before building `clean_buses`:

| Issue Observed | Source | Rule Applied in `Backend/clean_db.py` |
| :--- | :--- | :--- |
| Out-of-scope / corrupted GPS coordinates (e.g. Indian Ocean, Atlantic Ocean, Netherlands, Dublin) | BODS SIRI-VM | Filter `latitude BETWEEN 49.8 AND 55.82` AND `longitude BETWEEN -5.8 AND 1.85` |
| Inactive / decommissioned origin or destination stops | BODS vs. NaPTAN mismatch | Exclude where `origin_stop_status = 'inactive'` or `destination_stop_status = 'inactive'` |
| Test / placeholder stops and operators (`DEAD`, `DELETED`, `DummyOperator`) | NaPTAN / BODS | Explicit exclusion of invalid stop names and dummy operator codes |
| Missing line identifier (`PublishedLineName` and `LineRef` both NULL) | BODS SIRI-VM | Filter `line_name IS NOT NULL` |
| Future-clock GPS timestamps | Vehicle onboard clock drift | Filter `recorded_at <= snapshot_ts + INTERVAL '5 minutes'` |

### 2.2 Coordinate Recovery (OSGB36 → WGS84)
In the official NaPTAN CSV, **`34,096` stops (`7.8%`)** had `NULL` WGS84 `Latitude` and `Longitude` — affecting entire cities including **Norwich**, **Cambridge**, and **Peterborough** — while still providing British National Grid coordinates (`Easting`, `Northing`).

[Backend/stop.py](../Backend/stop.py) applies a vectorized **OSGB36 (Airy 1830 Transverse Mercator + 7-parameter Helmert transformation) → WGS84** conversion, reducing missing coordinates from `34,096` to **`0` across all `435,864` stops**.

### 2.3 Text Normalization & Hub Disambiguation
- **Case & suffix normalization (`clean_city`):** West Midlands cities appeared in ALL CAPS (`BIRMINGHAM`, `COVENTRY`, `WOLVERHAMPTON`, etc.) alongside Title Case duplicates; city-centre suffixes (`Manchester City Centre` vs `Manchester`) and `Newcastle upon Tyne` vs `Newcastle` split single urban markets. `clean_city` standardizes these while preserving distinct named locations (e.g. `The Trafford Centre`, `Newcastle Under Lyme`, `Barrow-in-Furness`). Placeholder city `(needs entering)` is mapped to `NULL`.
- **Stand / bay consolidation (`clean_stop`):** Large bus stations appeared fragmented across individual bays (`Stand A`, `Bay 12`, `Platform 3`), splitting Middlesbrough, Durham, Warrington, and Swansea into 10–19 separate rows. A strict, context-sensitive regex strips trailing bay/stand identifiers and standardizes `Bus Stn` / `bus station` → `Bus Station`, without altering real place names (*Torbay*, *Rosebay*, *Colwyn Bay*, *Bay Horse*).
- **3-part hub key `(city, locality, station)`:** Grouping only by `(city, station)` merged same-named stops in different villages within the same county/district up to `37.1 km` apart (e.g. Scarborough, Northumberland, Harrogate). Including `locality` eliminates all coordinate collisions above 1 km (maximum intra-hub spread: `503 m`).
- **Line & street cleanup:** Underscores in line names are replaced with spaces and uppercased (`UPPER(line_name)`) to prevent case-split duplicates. Placeholder streets (`-`, `unnamed`, `unknown`) are mapped to `NULL`, and ALL-CAPS street names are converted to Title Case.

### 2.4 GPS Freshness & Schedule Outliers (Flagged, Not Dropped)
- **Stale GPS pings (`~22%` of raw rows):** BODS retains vehicles whose last GPS ping is 15 minutes to 24 hours old (typically parked at depots or paused between shifts). Rather than discarding them in storage, every vehicle is tagged into `gps_freshness` (`fresh_5m`, `recent_15m`, `stale_15m+`), and the dashboard defaults to **`Active buses only` (`fresh_5m`)** with a sidebar toggle to inspect full-feed totals.
- **Schedule arrival outliers:** Raw `recorded_at - destination_aimed_arrival` contains extreme outliers ranging from `-11.3h` to `+47h`, and `65.4%` of `stale_15m+` vehicles appear "late" solely because their feed froze at a terminus. Punctuality is therefore evaluated only on non-stale vehicles (`gps_freshness <> 'stale_15m+'`) within `[-120, +120]` minutes, with extreme values flagged via `is_schedule_outlier`.

---

## 3. Metric Definitions

- **Total Activity (Trip-Ends):** `Departures + Arrivals` for each hub, counting active vehicles originating from or bound for that station in the snapshot.
- **On-Schedule % (UK DfT Standard):** Percentage of tracked arriving vehicles (`gps_freshness <> 'stale_15m+'`, delta within `[-120, +120]` min) not running more than **`+5 minutes`** past `destination_aimed_arrival`, aggregated over the rolling **12-month** station history. Negative values represent vehicles still in transit toward their destination, not early arrivals.
- **Herfindahl-Hirschman Index (HHI):** Standard antitrust market concentration metric computed across **all** active operators in the filtered selection:
  $$\text{HHI} = \sum_{i=1}^{N} s_i^2 \quad \text{(range: } 0 \text{ to } 10{,}000\text{)}$$
  Thresholds follow modern antitrust guidance: `< 1,000` Competitive, `1,000–1,799` Moderately concentrated, `>= 1,800` Highly concentrated.
- **Route Type Breakdown:**
  - **Inter-city:** `origin_city != destination_city`
  - **Intra-city:** `origin_city == destination_city` and `origin_stop != destination_stop`
  - **Circular:** `origin_city == destination_city` and `origin_stop == destination_stop`
- **Unbiased Hourly Profile:** Computed via a `LEFT JOIN` against all collected snapshot timestamps converted to `Europe/London` local time (handling GMT/BST transitions automatically), ensuring hours where a filtered station has zero buses contribute `0` rather than inflating the average.

---

## 4. Sampling Design & Storage Architecture

### Hourly Cross-Sectional Snapshots & Anti-Aliasing
The median scheduled trip duration in the dataset is **`56 minutes`** (measured across `18,065` trips with complete departure/arrival times). Consequently, an hourly snapshot captures the **instantaneous active fleet stock** currently operating across the network — not a cumulative count of daily departures.

Because many UK bus routes operate on **clockface schedules** (e.g., departing on the hour or half-hour), sampling at the exact same minute every day can introduce systematic aliasing on low-frequency rural routes. To mitigate this at zero extra compute cost, [.github/workflows/update_data.yml](../.github/workflows/update_data.yml) rotates the ingestion minute across all four quarters of the hour based on the day of the month (strictly 24 runs/day):
- Days `1, 5, 9, 13, 17, 21, 25, 29` → `:07`
- Days `2, 6, 10, 14, 18, 22, 26, 30` → `:22`
- Days `3, 7, 11, 15, 19, 23, 27, 31` → `:37`
- Days `4, 8, 12, 16, 20, 24, 28` → `:52`

Over a full month, every day of the week is sampled evenly across all four quarter-hours.

### Resilience & Storage Footprint
- **Monthly Parquet sharding:** `Parquet/history_stations/YYYY-MM.parquet` partitions station history by UTC month (`SMALLINT`/`INTEGER` types, ZSTD compression, sorted by `(city, locality, station, snapshot_ts)`), keeping each shard around `20–25 MB` — well below GitHub's `100 MB` file limit — with automatic pruning beyond the `365-day` (`8,760h`) rolling window.
- **Monthly Git commits:** Within each UTC month, the workflow amends the month's single data commit (`git commit --amend --no-edit` + `git push --force-with-lease`), keeping repository history compact (~12 data commits/year instead of 8,760).
- **Failure protection:** `download_siri_xml` retries transient network errors up to 3 times with backoff (`5s`, `15s`); `MIN_EXPECTED_BUSES = 200` aborts broken/empty feeds while still permitting quiet 03:00 AM and public-holiday snapshots; all Parquet writes use atomic `.tmp.parquet` replacement and schema verification so existing history is never overwritten or corrupted.

---

## 5. Known Methodological Limitations

1. **Instantaneous stock vs. daily volume:** Metrics reflect concurrent active vehicles at snapshot time, not total scheduled daily journeys or passenger ridership (passenger counts and ticket sales are not published in UK open bus data).
2. **Short low-frequency routes:** Rural services under 20 minutes running once per hour have a lower detection probability per snapshot than frequent urban services, though the 4-quarter minute rotation removes systematic phase bias over time.
3. **Unmatched operator stop codes (~3.5–5%):** Certain long-distance or municipal operators (e.g., National Express `NATX`, Nottingham City Transport `NCTR`) occasionally omit `OriginRef` or use non-NaPTAN codes. Those vehicles remain in national fleet/operator totals (`latest_buses.parquet`) so operators are not erased, and appear under `Unknown` when city-level attributes are absent.
4. **Greater London administrative hierarchy:** Under NaPTAN's `ParentLocalityName` hierarchy, most Transport for London (`TFLO`) stops map to `London`, while several outer-borough stops retain their local borough/town name (e.g., `Croydon`, `Harrow`, `Hackney`).
5. **Heterogeneous NaPTAN stop naming:** `CommonName` conventions vary across England and Wales's ~100 local transport authorities (formal interchange names, street names, or landmarks).
6. **Zero-bearing GPS default:** Roughly `7%` of raw GPS pings report `bearing = 0`, which on many vehicle telematics units represents a stationary default rather than true North.
