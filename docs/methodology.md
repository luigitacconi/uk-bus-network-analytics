# Methodology, Data Quality Audit & Limitations

This document records the empirical findings from auditing the official UK bus telemetry feeds, the cleaning and aggregation rules implemented in the pipeline, and the methodological boundaries to keep in mind when interpreting the dashboard. For infrastructure, storage, and automation details, see [docs/architecture.md](architecture.md).

---

## 1. Data Sources & Geographic Scope

| Source | Content | Update Cadence | Role in Pipeline |
| :--- | :--- | :--- | :--- |
| **UK DfT BODS SIRI-VM** (`bulk_archive`) | Live vehicle positions, operator code, line name, origin/destination stop codes, aimed departure/arrival timestamps | Real-time feed, sampled every 30 min | Primary telemetry input ([Backend/raw_db.py](../Backend/raw_db.py)) |
| **UK DfT NaPTAN** (`Stops.csv`) | `435,864` official UK public transport stops (`388,184` active, `47,679` inactive, `1` pending) | Static national reference | Geocoding, city/locality hierarchy, street names ([Backend/stop.py](../Backend/stop.py)) |

### Why England & Wales?
Publishing live AVL telemetry to BODS is legally mandated under the **Bus Services Act 2017** for England (with strong coverage into Wales), whereas Scotland has no legal mandate (Glasgow, Dundee, and Inverness are absent; only one Aberdeen operator publishes voluntarily). Raw feeds also occasionally contain cross-border vehicles in Dublin, Ireland (`26` vehicles observed in audit snapshots).

To maintain consistent national coverage, both Backend and Frontend enforce identical England & Wales bounding coordinates:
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
- **Case & suffix normalization (`clean_city`):** West Midlands cities appeared in ALL CAPS (`BIRMINGHAM`, `COVENTRY`, `WOLVERHAMPTON`, etc.) alongside Title Case duplicates; city-centre suffixes (`Manchester City Centre` vs `Manchester`) and `Newcastle upon Tyne` vs `Newcastle` split single urban markets. `clean_city` standardizes these while preserving distinct named places (e.g. `The Trafford Centre`, `Newcastle Under Lyme`, `Barrow-in-Furness`). Placeholder city `(needs entering)` is mapped to `NULL`.
- **Stand / bay consolidation (`clean_stop`):** Large bus stations appeared fragmented across individual bays (`Stand A`, `Bay 12`, `Platform 3`), splitting Middlesbrough, Durham, Warrington, and Swansea into 10–19 separate rows. A strict, context-sensitive regex strips trailing bay/stand identifiers and standardizes `Bus Stn` / `bus station` → `Bus Station`, without altering real place names (*Torbay*, *Rosebay*, *Colwyn Bay*, *Bay Horse*).
- **3-part hub key `(city, locality, station)`:** Grouping only by `(city, station)` merged same-named stops in different villages within the same county/district up to `37.1 km` apart (e.g. Scarborough, Northumberland, Harrogate). Including `locality` eliminates all coordinate collisions above 1 km (maximum intra-hub spread: `503 m`).
- **Line & street cleanup:** Underscores in line names are replaced with spaces and uppercased (`UPPER(line_name)`) to prevent case-split duplicates. Placeholder streets (`-`, `unnamed`, `unknown`) are mapped to `NULL`, and ALL-CAPS street names are converted to Title Case.

### 2.4 GPS Freshness & Schedule Outliers (Flagged, Not Dropped)
- **Stale GPS pings (`~22%` of raw rows):** BODS retains vehicles whose last GPS ping is 15 minutes to 24 hours old (typically parked at depots or paused between shifts). Every vehicle is tagged into `gps_freshness` (`fresh_5m`, `recent_15m`, `stale_15m+`); the dashboard defaults to **`Active buses only` (`fresh_5m`)** with a sidebar toggle to inspect full-feed totals.
- **Schedule arrival outliers:** Raw `recorded_at - destination_aimed_arrival` spans from `-11.3h` to `+47h`, and `65.4%` of `stale_15m+` vehicles appear "late" solely because their feed froze at a terminus. Punctuality is therefore computed only on non-stale vehicles (`gps_freshness <> 'stale_15m+'`) within `[-120, +120]` minutes, with extreme values flagged via `is_schedule_outlier`.

---

## 3. Metric Definitions

- **Total Activity (Trip-Ends):** `Departures + Arrivals` per hub, counting active vehicles originating from or bound for that station in the snapshot.
- **On-Schedule % (UK DfT Standard):** Percentage of tracked arriving vehicles (`gps_freshness <> 'stale_15m+'`, delta within `[-120, +120]` min) running no more than **`+5 minutes`** past `destination_aimed_arrival`, aggregated across the rolling **12-month** station history. Negative deltas represent vehicles still in transit toward their terminus, not early arrivals.
- **Herfindahl-Hirschman Index (HHI):** Antitrust market concentration index computed across **all** active operators in the current selection:
  $$\text{HHI} = \sum_{i=1}^{N} s_i^2 \quad \text{(scale: } 0 \text{ to } 10{,}000\text{)}$$
  Thresholds: `< 1,000` Competitive · `1,000–1,799` Moderately concentrated · `>= 1,800` Highly concentrated.
- **Route Type Breakdown:**
  - **Inter-city:** `origin_city != destination_city`
  - **Intra-city:** `origin_city == destination_city` and `origin_stop != destination_stop`
  - **Circular:** `origin_city == destination_city` and `origin_stop == destination_stop`
- **Unbiased Hourly Profile:** Computed via a `LEFT JOIN` against all collected snapshot timestamps converted to UK local time (`Europe/London`, automatic GMT/BST handling), so hours with zero buses at a filtered station correctly contribute `0` to the average.

---

## 4. 30-Minute Sampling Design

The median scheduled trip duration in the dataset is **`56 minutes`** (measured across `18,065` trips with complete departure/arrival times). Sampling every **30 minutes** (`48` snapshots/day) captures the **instantaneous active fleet stock** roughly twice per median trip, providing stable coverage across both high-frequency urban corridors and shorter local services. *(See [docs/architecture.md](architecture.md) for scheduling, storage, and failure-protection details.)*

---

## 5. Known Methodological Limitations

1. **Instantaneous snapshot, not daily trip totals:** Metrics measure how many buses are *active at snapshot time*, not total daily departures or passenger ridership (ticket sales and passenger counts are not published in UK open bus data).
2. **Very short rural routes (< 20 minutes):** With snapshots taken every 30 minutes, a short local shuttle running for 15 minutes once per hour may fall between two captures. Urban and regional routes (median duration `56 min`) are captured consistently.
3. **Missing NaPTAN stop codes (~3.5–5% of vehicles):** Certain operators (e.g. National Express `NATX`, Nottingham `NCTR`) transmit trips without a NaPTAN stop code. To avoid distorting market shares, these vehicles remain in national totals and operator charts, appearing under `Unknown` when city-level stop matching is unavailable.
4. **Greater London vs. outer boroughs:** In NaPTAN, most London stops (`TFLO`) map to `London`, while several outer boroughs (`Croydon`, `Harrow`, `Hackney`) remain listed under their own local name.
5. **Non-uniform station naming:** Each UK local transport authority follows its own naming conventions in NaPTAN, so formal bus stations (`Haymarket Bus Station`), street names (`Kingston Road`), and landmarks (`Railway Station`) coexist on the map.
