# Methodology, Data Quality Audit & Limitations

This document records the empirical findings from auditing the official UK bus telemetry feeds, the cleaning and aggregation rules implemented in the pipeline, and the methodological boundaries to keep in mind when interpreting the dashboard. For infrastructure, storage, and automation details, see [docs/architecture.md](architecture.md).

---

## 1. Data Sources & Geographic Scope

| Source | Content | Update Cadence | Role in Pipeline |
| :--- | :--- | :--- | :--- |
| **UK DfT BODS SIRI-VM** (`bulk_archive`) | Live vehicle positions, operator code, line name, origin/destination stop codes, aimed departure/arrival timestamps | Real-time feed, sampled every 30 min | Primary telemetry input ([Backend/raw_db.py](../Backend/raw_db.py)) |
| **UK DfT NaPTAN** (`Stops.csv`) | `435,864` official UK public transport stops (`388,184` active, `47,679` inactive, `1` pending) | Static national reference | Geocoding, city/locality hierarchy, street names ([Backend/stop.py](../Backend/stop.py)) |

### Why England & Wales?
Publishing live AVL telemetry to BODS is legally mandated under the **Bus Services Act 2017** for England (with strong coverage into Wales), whereas Scotland has no legal mandate (Glasgow, Dundee, and Inverness are absent; only a few Scottish Borders/Aberdeen routes publish voluntarily). Raw feeds also occasionally contain cross-border vehicles in Dublin, Ireland (`26` vehicles observed in audit snapshots).

To maintain clean England & Wales coverage, [Backend/clean_db.py](../Backend/clean_db.py) enforces both geographic bounding coordinates and official NaPTAN ATCO nation prefixes:
- `latitude BETWEEN 49.8 AND 55.82` and `longitude BETWEEN -5.8 AND 1.85`
- Excludes Scottish NaPTAN stop codes (`LEFT(ATCOCode, 1) = '6'`, removing Scottish Borders and SW Scotland stops cleanly while keeping northern England hubs such as Berwick-upon-Tweed `310` and Carlisle `090`).

---

## 2. Empirical Data Quality Audit & Cleaning Rules

Measured across **237+ automated snapshots** (`~25,700` raw vehicles per pull on average; `100%` unique on `(operator_ref, vehicle_ref)`, `0` join fan-out against NaPTAN `ATCOCode`).

### 2.1 Hard Exclusions (~0.84% of raw rows across 24h)
Records with objectively invalid attributes or outside England & Wales scope are excluded before building `clean_buses`:

| Issue Observed | Source | Rule Applied in `Backend/clean_db.py` |
| :--- | :--- | :--- |
| Out-of-scope / corrupted GPS coordinates (e.g. Indian Ocean, Atlantic Ocean, Netherlands, Dublin) & Scottish `6xx` stops | BODS SIRI-VM / NaPTAN | Filter `latitude BETWEEN 49.8 AND 55.82`, `longitude BETWEEN -5.8 AND 1.85`, and `LEFT(origin/destination_ref, 1) <> '6'` |
| Inactive / decommissioned origin or destination stops | BODS vs. NaPTAN mismatch | Exclude where `origin_stop_status = 'inactive'` or `destination_stop_status = 'inactive'` |
| Test / placeholder stops and operators (`DEAD`, `DELETED`, `DummyOperator`) | NaPTAN / BODS | Explicit exclusion of invalid stop names and dummy operator codes |
| Missing line identifier (`PublishedLineName` and `LineRef` both NULL) | BODS SIRI-VM | Filter `line_name IS NOT NULL` |
| Future-clock GPS timestamps | Vehicle onboard clock drift | Filter `recorded_at <= snapshot_ts + INTERVAL '5 minutes'` |

### 2.2 Coordinate Recovery (OSGB36 → WGS84)
In the official NaPTAN CSV, **`34,096` stops (`7.8%`)** had `NULL` WGS84 `Latitude` and `Longitude` — affecting entire cities including **Norwich**, **Cambridge**, and **Peterborough** — while still providing British National Grid coordinates (`Easting`, `Northing`).

[Backend/stop.py](../Backend/stop.py) applies a vectorized **OSGB36 (Airy 1830 Transverse Mercator + 7-parameter Helmert transformation) → WGS84** conversion (verified accuracy across 50,000 stops: median error `0.4 m`, p99 `2.7 m`), reducing missing coordinates from `34,096` to **`0` across all `435,864` stops**.

### 2.3 Text Normalization & Hub Disambiguation
- **Case, punctuation & suffix normalization (`clean_city`):** West Midlands cities appeared in ALL CAPS (`BIRMINGHAM`, `COVENTRY`, `WOLVERHAMPTON`, etc.) alongside Title Case duplicates; city-centre suffixes (`Manchester City Centre` vs `Manchester`), `Newcastle upon Tyne` vs `Newcastle`, and 7 hyphen/apostrophe/case variants (*Barton-upon-Humber*, *Berwick-upon-Tweed*, *Bishop's Stortford*, *Morpeth*, *Newton-le-Willows*, *Rawtenstall*, *Walton-on-Thames*) split urban filters. `clean_city` standardizes all of them while preserving distinct named places (*The Trafford Centre*, *Newcastle Under Lyme*, *Barrow-in-Furness*) and short acronyms (*DVLA*). Placeholder city `(needs entering)` is mapped to `NULL`.
- **Stand / bay / stop consolidation (`clean_stop`):** Large bus stations appeared fragmented across individual bays (`Stand A`, `stand 14`, `Bay 12`, `Platform 3`, `Stop G`). A case-insensitive, context-sensitive regex strips trailing single-letter and numeric bay/stand/stop identifiers and standardizes `Bus Stn` / `bus station` → `Bus Station`, without altering real place names (*Torbay*, *Rosebay*, *Colwyn Bay*, *Bay Horse*).
- **3-part hub key `(city, locality, station)`:** Grouping only by `(city, station)` merged same-named stops in different villages within the same county/district up to `37.1 km` apart (e.g. Scarborough, Northumberland, Harrogate). Including `locality` eliminates all coordinate collisions above `1 km` (max observed intra-hub spread: `~650 m`).
- **Line & street cleanup:** Underscores in line names are replaced with spaces and uppercased (`UPPER(line_name)`) to prevent case-split duplicates. Placeholder streets (`-`, `unnamed`, `unknown`) are mapped to `NULL`, and ALL-CAPS street names are converted to Title Case.

### 2.4 GPS Freshness & Schedule Outliers (Flagged, Not Dropped)
- **Stale GPS pings (`~23–24%` daytime, `~51%` 24h average):** BODS retains vehicles whose last GPS ping is 15 minutes to 24 hours old (parked at depots or between shifts — reaching ~98% at 03:00 AM). Every vehicle is tagged into `gps_freshness` (`fresh_5m`, `recent_15m`, `stale_15m+`); the dashboard defaults to **`Active buses only` (`fresh_5m`)** with a sidebar toggle to inspect full-feed totals.
- **Schedule arrival outliers:** Raw `recorded_at - destination_aimed_arrival` contains extreme outliers (spanning from `-14h` to `+125h` in audit snapshots), and parked `stale_15m+` vehicles appear "late" solely because their feed froze at a terminus. Terminus punctuality therefore excludes `stale_15m+` vehicles and restricts deltas to `[-120, +120]` minutes, flagging extreme values via `is_schedule_outlier`.

---

## 3. Metric Definitions

- **Metric Time Bases:** **Stations, Total Activity, Departures, Arrivals, Max Lines, Operator Share / HHI, and Route Type Breakdown** reflect the **latest 30-minute snapshot** (`latest_buses.parquet` / latest timestamp of `history_stations`), whereas **Not Overdue (+5m) %** and **Average Traffic by Hour of Day** aggregate across the **rolling station history** (`history_stations/*.parquet`).
- **Total Activity (Trip-Ends):** `Departures + Arrivals` per hub, counting active vehicles originating from or bound for that station in the snapshot. Because each active vehicle has an origin and a destination hub, summing trip-ends across all stations (including in the 24-hour hourly profile) counts each full trip once at its origin and once at its destination.
- **Not Overdue (+5m) %:** Among tracked non-stale arriving vehicles (`gps_freshness <> 'stale_15m+'`, delta within `[-120, +120]` min), the percentage not running more than **`+5 minutes`** past `destination_aimed_arrival`, aggregated across the rolling history. *(Note: this includes buses still en route whose scheduled arrival is still in the future — negative deltas — and therefore measures the share of active buses not yet overdue by >5 min rather than official UK DfT Traffic Commissioners departure-point punctuality.)*
- **Herfindahl-Hirschman Index (HHI):** Antitrust market concentration index computed across **all** active operators in the current selection:
  $$\text{HHI} = \sum_{i=1}^{N} s_i^2 \quad \text{(scale: } 0 \text{ to } 10{,}000\text{)}$$
  Thresholds: `< 1,000` Competitive · `1,000–1,799` Moderately concentrated · `>= 1,800` Highly concentrated. *(Caveat: Transport for London publishes contracted bus fleets under the single aggregate code `TFLO`, which elevates both London and national HHI compared to underlying operating companies.)*
- **Route Type Breakdown (Active Buses):** Evaluated on buses with known `origin_city` and `destination_city` (excluding `Unknown`):
  - **Circular:** identical full hub key `(city, locality, station)` for origin and destination.
  - **Intra-city:** same city **or** geodesic Haversine distance `< 5 km` between origin and destination stops (prevents short London-to-borough hops from inflating `Inter-city`).
  - **Inter-city:** different cities **and** Haversine distance `>= 5 km`.
- **Unbiased Hourly Profile:** Computed via a `LEFT JOIN` against all collected snapshot timestamps converted to UK local time (`Europe/London`, automatic GMT/BST handling), so hours with zero buses at a filtered station correctly contribute `0` to the average.

---

## 4. 30-Minute Sampling Design

The median scheduled trip duration in the dataset is **`56 minutes`** (measured across `18,065` trips with complete departure/arrival times). Sampling every **30 minutes** (`48` snapshots/day) captures the **instantaneous active fleet stock** roughly twice per median trip, providing stable coverage across both high-frequency urban corridors and shorter local services. *(See [docs/architecture.md](architecture.md) for scheduling, storage, and failure-protection details.)*

---

## 5. Known Methodological Limitations

1. **Instantaneous snapshot, not daily trip totals:** Metrics measure how many buses are *active at snapshot time*, not total daily departures or passenger ridership (ticket sales and passenger counts are not published in UK open bus data).
2. **Very short rural routes (< 20 minutes):** With snapshots taken every 30 minutes, a short local shuttle running for 15 minutes once per hour may fall between two captures. Urban and regional routes (median duration `56 min`) are captured consistently.
3. **Missing NaPTAN stop codes (~3.5–5% of vehicles):** Certain operators (e.g. National Express `NATX`, Nottingham `NCTR`) transmit trips without a NaPTAN stop code. To avoid distorting operator market shares, these vehicles remain in national operator totals, while being excluded from city-dependent breakdowns (`Route type breakdown`).
4. **Greater London vs. outer boroughs & `TFLO` aggregation:** In NaPTAN, most London stops (`TFLO`) map to `London`, while several outer boroughs (`Croydon`, `Harrow`, `Hackney`) remain listed under their own local name; additionally, `TFLO` groups multiple contracted London operators under one code, elevating London/national HHI.
5. **Non-uniform station naming & rolling shard window:** Each UK local transport authority follows its own naming conventions in NaPTAN (formal bus stations, street names, or landmarks), and monthly shard pruning retains between 12 and 13 calendar months of history at any given time.
6. **Static NaPTAN reference snapshot:** `stops_lookup.parquet` is generated from the `2026-12-03` NaPTAN release and remains static across automated runs; periodic manual refreshes are recommended to reflect stop additions, renamings, or decommissionings over a 12-month horizon.
