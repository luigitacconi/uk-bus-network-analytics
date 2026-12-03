from pathlib import Path

BASE_DIR = Path(__file__).absolute().parent.parent
PARQUET_DIR = BASE_DIR / "Parquet"
STOPS_PARQUET = PARQUET_DIR / "stops_lookup.parquet"
LATEST_PARQUET = PARQUET_DIR / "latest_buses.parquet"
HISTORY_PARQUET = PARQUET_DIR / "history_fleet.parquet"
STATIONS_DIR = PARQUET_DIR / "history_stations"
RUNS_PARQUET = PARQUET_DIR / "pipeline_runs.parquet"

RETENTION_HOURS = 365 * 24  # Exact 8,760-hour (1-year) rolling window (DST-safe)
ONTIME_TOLERANCE_MIN = 5   # Official UK DfT bus punctuality threshold (+5 min)
MIN_EXPECTED_BUSES = 200   # Safety guard: catches outages/empty feeds without aborting quiet 3am/holiday runs


def append_parquet(con, new_table, target_path, order_by, keep_hours=None):
    stats = con.sql(f"SELECT COUNT(*), MAX(snapshot_ts) FROM {new_table}").fetchall()[0]
    row_count, max_ts = stats[0], stats[1]
    if row_count == 0 or max_ts is None:
        raise RuntimeError(f"Refusing to append empty or NULL-timestamp batch into {target_path.name}")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(".tmp.parquet")

    if target_path.exists():
        old_data = con.read_parquet(str(target_path))
        old_cols = old_data.columns
        new_cols = con.table(new_table).columns
        if old_cols != new_cols:
            raise RuntimeError(
                f"Schema mismatch on {target_path.name}: existing={old_cols} vs new={new_cols}"
            )

        date_filter = (
            f"AND snapshot_ts >= (SELECT MAX(snapshot_ts) FROM {new_table}) - INTERVAL '{keep_hours} hours'"
            if keep_hours is not None
            else ""
        )
        merged = con.sql(f"""
            SELECT * FROM old_data
            WHERE snapshot_ts IS DISTINCT FROM (SELECT MAX(snapshot_ts) FROM {new_table})
            {date_filter}
            UNION ALL
            SELECT * FROM {new_table}
            ORDER BY {order_by}
        """)
    else:
        merged = con.sql(f"SELECT * FROM {new_table} ORDER BY {order_by}")

    merged.write_parquet(str(tmp_path), compression="zstd")
    tmp_path.replace(target_path)


def prune_old_station_shards(con, max_ts):
    """Remove monthly station shards older than the 12-month retention window."""
    if not STATIONS_DIR.exists():
        return
    cutoff_month = con.sql(
        f"SELECT strftime((TIMESTAMP '{max_ts}' - INTERVAL '{RETENTION_HOURS} hours'), '%Y-%m')"
    ).fetchall()[0][0]
    for shard in STATIONS_DIR.glob("*.parquet"):
        if shard.stem < cutoff_month:
            shard.unlink()


def build_clean_buses(con, raw_df):
    stops = con.read_parquet(str(STOPS_PARQUET))

    con.execute("""
        CREATE OR REPLACE TEMP MACRO clean_city(c) AS (
            CASE
                WHEN c IS NULL OR LOWER(TRIM(c)) IN ('', '(needs entering)') THEN NULL
                WHEN LOWER(TRIM(c)) = 'barrow-in-furness' THEN 'Barrow-in-Furness'
                ELSE REPLACE(
                    REGEXP_REPLACE(
                        CASE
                            WHEN c = UPPER(c) AND LENGTH(c) > 2
                            THEN list_aggregate(
                                list_transform(
                                    string_split(LOWER(c), ' '),
                                    lambda w: UPPER(w[1]) || w[2:]
                                ),
                                'string_agg', ' '
                            )
                            ELSE c
                        END,
                        ' (City|Town) Centre$', ''
                    ),
                    'Newcastle upon Tyne', 'Newcastle'
                )
            END
        );
    """)

    # Strict stand/bay/platform stripper: requires space before keyword + short alphanumeric code
    # (never mangles real names like Torbay Road, Rosebay Avenue, Colwyn Bay, or Bay Horse)
    con.execute("""
        CREATE OR REPLACE TEMP MACRO clean_stop(s) AS (
            CASE
                WHEN s IS NULL OR LOWER(TRIM(s)) IN ('', 'deleted', 'dead') THEN NULL
                ELSE COALESCE(
                    NULLIF(
                        TRIM(
                            REGEXP_REPLACE(
                                REGEXP_REPLACE(
                                    REGEXP_REPLACE(
                                        REGEXP_REPLACE(
                                            REGEXP_REPLACE(TRIM(s), '\\s+', ' ', 'g'),
                                            '\\s+\\((Stand|Bay|Platform|Stop|Stance)\\s+[A-Za-z0-9]{1,3}\\)$', '', 'i'
                                        ),
                                        '\\s+-?\\s*(Stand|Bay|Platform|Stance)\\s+[A-Z]?\\d{1,2}[A-Z]?$', ''
                                    ),
                                    '\\bbus stn\\b', 'Bus Station', 'i'
                                ),
                                '\\bbus station\\b', 'Bus Station', 'i'
                            )
                        ),
                        ''
                    ),
                    REGEXP_REPLACE(TRIM(s), '\\s+', ' ', 'g')
                )
            END
        );
    """)

    con.execute("""
        CREATE OR REPLACE TEMP TABLE clean_buses AS
        WITH typed AS (
            SELECT
                TRY_CAST(recorded_at AS TIMESTAMPTZ) AS recorded_at,
                TRY_CAST(valid_until AS TIMESTAMPTZ) AS valid_until,
                TRIM(operator_ref) AS operator_ref,
                UPPER(
                    REGEXP_REPLACE(
                        COALESCE(
                            NULLIF(TRIM(REPLACE(line_name, '_', ' ')), ''),
                            NULLIF(TRIM(REPLACE(line_ref, '_', ' ')), '')
                        ),
                        '\\s+', ' ', 'g'
                    )
                ) AS line_name,
                LOWER(TRIM(direction)) AS direction,
                TRIM(origin_ref) AS origin_ref,
                TRIM(REPLACE(origin_name, '_', ' ')) AS origin_name_raw,
                TRIM(destination_ref) AS destination_ref,
                TRIM(REPLACE(destination_name, '_', ' ')) AS destination_name_raw,
                TRY_CAST(origin_aimed_departure AS TIMESTAMPTZ) AS origin_aimed_departure,
                TRY_CAST(destination_aimed_arrival AS TIMESTAMPTZ) AS destination_aimed_arrival,
                TRIM(vehicle_ref) AS vehicle_ref,
                CASE
                    WHEN TRY_CAST(bearing AS DOUBLE) BETWEEN 0 AND 360
                    THEN CAST(ROUND(TRY_CAST(bearing AS DOUBLE)) AS SMALLINT)
                    ELSE NULL
                END AS bearing,
                TRY_CAST(latitude AS DECIMAL(9,6)) AS latitude,
                TRY_CAST(longitude AS DECIMAL(9,6)) AS longitude
            FROM raw_df
        ),
        ref AS (
            -- Use run UTC time truncated to minute (immune to single future-clock GPS pings)
            SELECT date_trunc('minute', CURRENT_TIMESTAMP) AS snapshot_ts
        ),
        enriched AS (
            SELECT
                ref.snapshot_ts,
                t.recorded_at,
                t.valid_until,
                t.operator_ref,
                t.line_name,
                t.direction,
                CASE
                    WHEN t.direction IN ('inbound', 'outbound') THEN t.direction
                    WHEN t.direction IN ('clockwise', 'anticlockwise') THEN 'loop'
                    WHEN t.direction IN ('1', '2') THEN 'numeric_code'
                    WHEN t.direction IN ('northbound', 'southbound', 'eastbound', 'westbound') THEN 'compass'
                    ELSE 'other'
                END AS direction_group,
                t.vehicle_ref,
                t.bearing,
                t.latitude,
                t.longitude,

                clean_city(
                    COALESCE(NULLIF(orig.ParentLocalityName, ''), NULLIF(orig.Town, ''), orig.LocalityName)
                ) AS origin_city,
                COALESCE(NULLIF(orig.LocalityName, ''), clean_city(COALESCE(NULLIF(orig.ParentLocalityName, ''), orig.Town))) AS origin_locality,
                clean_stop(COALESCE(orig.CommonName, t.origin_name_raw)) AS origin_stop,
                orig.Street AS origin_street,
                orig.Latitude AS origin_lat,
                orig.Longitude AS origin_lon,
                orig.Status AS origin_stop_status,
                LOWER(TRIM(COALESCE(orig.CommonName, t.origin_name_raw, ''))) IN ('deleted', 'dead') AS origin_is_invalid,

                clean_city(
                    COALESCE(NULLIF(dest.ParentLocalityName, ''), NULLIF(dest.Town, ''), dest.LocalityName)
                ) AS destination_city,
                COALESCE(NULLIF(dest.LocalityName, ''), clean_city(COALESCE(NULLIF(dest.ParentLocalityName, ''), dest.Town))) AS destination_locality,
                clean_stop(COALESCE(dest.CommonName, t.destination_name_raw)) AS destination_stop,
                dest.Street AS destination_street,
                dest.Latitude AS destination_lat,
                dest.Longitude AS destination_lon,
                dest.Status AS destination_stop_status,
                LOWER(TRIM(COALESCE(dest.CommonName, t.destination_name_raw, ''))) IN ('deleted', 'dead') AS destination_is_invalid,

                t.origin_aimed_departure,
                t.destination_aimed_arrival,
                TRY_CAST(ROUND(date_diff('second', t.recorded_at, ref.snapshot_ts) / 60.0, 1) AS DECIMAL(8,1)) AS gps_age_min,
                CASE
                    WHEN date_diff('second', t.recorded_at, ref.snapshot_ts) <= 300 THEN 'fresh_5m'
                    WHEN date_diff('second', t.recorded_at, ref.snapshot_ts) <= 900 THEN 'recent_15m'
                    ELSE 'stale_15m+'
                END AS gps_freshness,
                -- Consistent England & Wales BODS bounds (excludes Dublin/Ireland and voluntary Aberdeen enclave)
                (
                    t.latitude BETWEEN 49.8 AND 55.82
                    AND t.longitude BETWEEN -5.8 AND 1.85
                ) AS in_gb_scope,
                CASE
                    WHEN t.destination_aimed_arrival IS NOT NULL
                    THEN TRY_CAST(ROUND(date_diff('second', t.destination_aimed_arrival, t.recorded_at) / 60.0, 1) AS DECIMAL(8,1))
                    ELSE NULL
                END AS raw_min_vs_aimed_arrival
            FROM typed AS t
            CROSS JOIN ref
            LEFT JOIN stops AS orig ON t.origin_ref = orig.ATCOCode
            LEFT JOIN stops AS dest ON t.destination_ref = dest.ATCOCode
        )
        SELECT
            snapshot_ts,
            recorded_at,
            valid_until,
            operator_ref,
            line_name,
            direction,
            direction_group,
            vehicle_ref,
            bearing,
            latitude,
            longitude,
            origin_city,
            origin_locality,
            origin_stop,
            origin_street,
            origin_lat,
            origin_lon,
            destination_city,
            destination_locality,
            destination_stop,
            destination_street,
            destination_lat,
            destination_lon,
            origin_aimed_departure,
            destination_aimed_arrival,
            gps_age_min,
            gps_freshness,
            CASE
                WHEN gps_freshness <> 'stale_15m+'
                 AND raw_min_vs_aimed_arrival BETWEEN -120 AND 120
                THEN raw_min_vs_aimed_arrival
                ELSE NULL
            END AS min_vs_aimed_arrival,
            (
                raw_min_vs_aimed_arrival IS NOT NULL
                AND raw_min_vs_aimed_arrival NOT BETWEEN -120 AND 120
            ) AS is_schedule_outlier
        FROM enriched
        WHERE in_gb_scope
          AND recorded_at IS NOT NULL
          AND recorded_at <= snapshot_ts + INTERVAL '5 minutes'
          AND line_name IS NOT NULL
          AND LOWER(COALESCE(operator_ref, '')) <> 'dummyoperator'
          AND NOT origin_is_invalid
          AND NOT destination_is_invalid
          AND COALESCE(origin_stop_status, 'active') <> 'inactive'
          AND COALESCE(destination_stop_status, 'active') <> 'inactive';
    """)

    clean_count = con.sql("SELECT COUNT(*) FROM clean_buses").fetchall()[0][0]
    if clean_count < MIN_EXPECTED_BUSES:
        raise RuntimeError(
            f"Safety abort: only {clean_count:,} clean buses (expected >= {MIN_EXPECTED_BUSES:,}). History preserved."
        )

    tmp_latest = LATEST_PARQUET.with_suffix(".tmp.parquet")
    con.table("clean_buses").write_parquet(str(tmp_latest), compression="zstd")
    tmp_latest.replace(LATEST_PARQUET)
    return clean_count


def update_fleet_history(con):
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE new_history AS
        SELECT
            snapshot_ts,
            origin_city,
            operator_ref,
            CAST(COUNT(*) AS INTEGER) AS total_buses,
            CAST(COUNT(*) FILTER (WHERE gps_freshness = 'fresh_5m') AS INTEGER) AS fresh_buses,
            CAST(COUNT(*) FILTER (WHERE gps_freshness = 'recent_15m') AS INTEGER) AS recent_buses,
            CAST(COUNT(*) FILTER (WHERE gps_freshness = 'stale_15m+') AS INTEGER) AS stale_buses,
            CAST(COUNT(DISTINCT line_name) AS SMALLINT) AS active_lines,
            CAST(ROUND(SUM(gps_age_min), 1) AS DOUBLE) AS sum_gps_age_min,
            CAST(COUNT(min_vs_aimed_arrival) AS INTEGER) AS valid_arrival_buses,
            CAST(COUNT(min_vs_aimed_arrival) FILTER (WHERE min_vs_aimed_arrival <= {ONTIME_TOLERANCE_MIN}) AS INTEGER) AS on_time_arrivals,
            CAST(ROUND(COALESCE(SUM(min_vs_aimed_arrival), 0), 1) AS DOUBLE) AS sum_min_vs_arrival,
            CAST(COUNT(*) FILTER (WHERE is_schedule_outlier) AS INTEGER) AS schedule_outliers
        FROM clean_buses
        GROUP BY snapshot_ts, origin_city, operator_ref;
    """)
    append_parquet(
        con,
        "new_history",
        HISTORY_PARQUET,
        order_by="origin_city, operator_ref, snapshot_ts",
        keep_hours=RETENTION_HOURS,
    )


def update_stations_history(con):
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE new_stations AS
        WITH events AS (
            SELECT
                snapshot_ts,
                origin_city AS city,
                origin_locality AS locality,
                origin_stop AS station,
                origin_street AS street,
                origin_lat AS lat,
                origin_lon AS lon,
                operator_ref,
                line_name,
                gps_freshness,
                1 AS is_dep,
                0 AS is_arr,
                NULL::DECIMAL(8,1) AS arr_delta
            FROM clean_buses
            WHERE origin_stop IS NOT NULL
              AND origin_lat IS NOT NULL
              AND origin_lat BETWEEN 49.8 AND 55.82
              AND origin_lon BETWEEN -5.8 AND 1.85
            UNION ALL
            SELECT
                snapshot_ts,
                destination_city AS city,
                destination_locality AS locality,
                destination_stop AS station,
                destination_street AS street,
                destination_lat AS lat,
                destination_lon AS lon,
                operator_ref,
                line_name,
                gps_freshness,
                0 AS is_dep,
                1 AS is_arr,
                min_vs_aimed_arrival AS arr_delta
            FROM clean_buses
            WHERE destination_stop IS NOT NULL
              AND destination_lat IS NOT NULL
              AND destination_lat BETWEEN 49.8 AND 55.82
              AND destination_lon BETWEEN -5.8 AND 1.85
        )
        SELECT
            snapshot_ts,
            city,
            locality,
            station,
            ANY_VALUE(street) FILTER (WHERE street IS NOT NULL) AS street,
            CAST(ROUND(AVG(lat), 6) AS DECIMAL(9,6)) AS station_lat,
            CAST(ROUND(AVG(lon), 6) AS DECIMAL(9,6)) AS station_lon,
            CAST(COUNT(*) FILTER (WHERE is_dep = 1 AND gps_freshness = 'fresh_5m') AS SMALLINT) AS fresh_departures,
            CAST(COUNT(*) FILTER (WHERE is_arr = 1 AND gps_freshness = 'fresh_5m') AS SMALLINT) AS fresh_arrivals,
            CAST(COUNT(*) FILTER (WHERE is_dep = 1) AS SMALLINT) AS total_departures,
            CAST(COUNT(*) FILTER (WHERE is_arr = 1) AS SMALLINT) AS total_arrivals,
            CAST(COUNT(DISTINCT line_name) FILTER (WHERE gps_freshness = 'fresh_5m') AS SMALLINT) AS fresh_lines,
            CAST(COUNT(DISTINCT operator_ref) FILTER (WHERE gps_freshness = 'fresh_5m') AS SMALLINT) AS fresh_operators,
            CAST(COUNT(DISTINCT line_name) AS SMALLINT) AS total_lines,
            CAST(COUNT(DISTINCT operator_ref) AS SMALLINT) AS total_operators,
            CAST(COUNT(arr_delta) AS SMALLINT) AS valid_arrivals,
            CAST(COUNT(arr_delta) FILTER (WHERE arr_delta <= {ONTIME_TOLERANCE_MIN}) AS SMALLINT) AS on_time_arrivals
        FROM events
        GROUP BY snapshot_ts, city, locality, station;
    """)

    # Shard monthly (Parquet/history_stations/YYYY-MM.parquet) so no file ever nears GitHub's 100 MB limit
    month_key, max_ts = con.sql(
        "SELECT strftime(MAX(snapshot_ts) AT TIME ZONE 'UTC', '%Y-%m'), CAST(MAX(snapshot_ts) AT TIME ZONE 'UTC' AS VARCHAR) FROM new_stations"
    ).fetchall()[0]
    shard_path = STATIONS_DIR / f"{month_key}.parquet"

    append_parquet(
        con,
        "new_stations",
        shard_path,
        order_by="city, locality, station, snapshot_ts",
        keep_hours=RETENTION_HOURS,
    )
    prune_old_station_shards(con, max_ts)


def update_pipeline_runs(con, raw_count):
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE new_run AS
        SELECT
            MAX(snapshot_ts) AS snapshot_ts,
            CAST({raw_count} AS INTEGER) AS raw_rows,
            CAST(COUNT(*) AS INTEGER) AS clean_rows,
            CAST({raw_count} - COUNT(*) AS INTEGER) AS excluded_rows,
            CAST(COUNT(*) FILTER (WHERE gps_freshness = 'fresh_5m') AS INTEGER) AS fresh_buses,
            CAST(COUNT(*) FILTER (WHERE gps_freshness = 'recent_15m') AS INTEGER) AS recent_buses,
            CAST(COUNT(*) FILTER (WHERE gps_freshness = 'stale_15m+') AS INTEGER) AS stale_buses,
            CAST(COUNT(*) FILTER (WHERE origin_city IS NULL) AS INTEGER) AS null_city_buses,
            CAST(COUNT(*) FILTER (WHERE is_schedule_outlier) AS INTEGER) AS schedule_outliers
        FROM clean_buses;
    """)
    append_parquet(con, "new_run", RUNS_PARQUET, order_by="snapshot_ts")
