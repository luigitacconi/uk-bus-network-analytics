from pathlib import Path

import duckdb
import pandas as pd
import streamlit as st

PARQUET_DIR = Path(__file__).absolute().parent.parent / "Parquet"
STATIONS_GLOB = str((PARQUET_DIR / "history_stations" / "*.parquet").as_posix())
BUSES_PATH = PARQUET_DIR / "latest_buses.parquet"


@st.cache_data(ttl="5m", max_entries=10, refresh_mode="background")
def load_latest_stations(fresh_only: bool):
    dep_col = "fresh_departures" if fresh_only else "total_departures"
    arr_col = "fresh_arrivals" if fresh_only else "total_arrivals"
    lines_col = "fresh_lines" if fresh_only else "total_lines"
    ops_col = "fresh_operators" if fresh_only else "total_operators"

    with duckdb.connect() as con:
        st_rel = con.read_parquet(STATIONS_GLOB)
        return con.sql(f"""
            WITH latest AS (
                SELECT
                    MAX(snapshot_ts) AS ts,
                    COUNT(DISTINCT CAST(snapshot_ts AT TIME ZONE 'Europe/London' AS DATE)) AS recorded_days
                FROM st_rel
            ),
            punctuality_hist AS (
                SELECT
                    COALESCE(city, 'Unknown') AS city_clean,
                    COALESCE(locality, COALESCE(city, 'Unknown')) AS locality_clean,
                    station,
                    SUM(on_time_arrivals) AS on_time_hist,
                    SUM(valid_arrivals) AS valid_arrivals_hist
                FROM st_rel
                GROUP BY 1, 2, 3
            )
            SELECT
                s.snapshot_ts,
                strftime(s.snapshot_ts AT TIME ZONE 'Europe/London', '%Y-%m-%d %H:%M UK') AS snapshot_uk_label,
                CAST(latest.recorded_days AS INTEGER) AS recorded_days,
                COALESCE(s.city, 'Unknown') AS city,
                COALESCE(s.locality, COALESCE(s.city, 'Unknown')) AS locality,
                s.station,
                COALESCE(s.street, 'Not listed') AS street,
                CAST(s.station_lat AS DOUBLE) AS lat,
                CAST(s.station_lon AS DOUBLE) AS lon,
                CAST(s.{dep_col} AS INTEGER) AS departures,
                CAST(s.{arr_col} AS INTEGER) AS arrivals,
                CAST(s.{dep_col} + s.{arr_col} AS INTEGER) AS activity,
                CAST(s.{lines_col} AS INTEGER) AS active_lines,
                CAST(s.{ops_col} AS INTEGER) AS active_operators,
                COALESCE(CAST(p.on_time_hist AS INTEGER), 0) AS on_time_hist,
                COALESCE(CAST(p.valid_arrivals_hist AS INTEGER), 0) AS valid_arrivals_hist,
                CASE
                    WHEN p.valid_arrivals_hist > 0
                    THEN ROUND(100.0 * p.on_time_hist / p.valid_arrivals_hist, 1)
                    ELSE NULL
                END AS punctuality_pct
            FROM st_rel AS s
            JOIN latest ON s.snapshot_ts = latest.ts
            LEFT JOIN punctuality_hist AS p
              ON p.station = s.station
             AND p.city_clean = COALESCE(s.city, 'Unknown')
             AND p.locality_clean = COALESCE(s.locality, COALESCE(s.city, 'Unknown'))
            WHERE s.station_lat IS NOT NULL
              AND s.station_lon IS NOT NULL
              AND (s.{dep_col} + s.{arr_col}) > 0
            ORDER BY activity DESC
        """).df()


@st.cache_data(ttl="5m", max_entries=100, refresh_mode="background")
def load_selection_details(fresh_only: bool, station_keys=None, single_station_key=None):
    fresh_sql = "AND b.gps_freshness = 'fresh_5m'" if fresh_only else ""

    with duckdb.connect() as con:
        buses = con.read_parquet(str(BUSES_PATH))

        if station_keys is not None:
            sel_df = pd.DataFrame(station_keys, columns=["city", "locality", "station"])
            con.execute(f"""
                CREATE TEMP TABLE selected_buses AS
                SELECT b.*
                FROM buses AS b
                WHERE 1=1 {fresh_sql}
                  AND (
                      EXISTS (
                          SELECT 1 FROM sel_df s
                          WHERE s.station = b.origin_stop
                            AND s.city = COALESCE(b.origin_city, 'Unknown')
                            AND s.locality = COALESCE(b.origin_locality, COALESCE(b.origin_city, 'Unknown'))
                      )
                      OR EXISTS (
                          SELECT 1 FROM sel_df s
                          WHERE s.station = b.destination_stop
                            AND s.city = COALESCE(b.destination_city, 'Unknown')
                            AND s.locality = COALESCE(b.destination_locality, COALESCE(b.destination_city, 'Unknown'))
                      )
                  )
            """)
        else:
            con.execute(f"""
                CREATE TEMP TABLE selected_buses AS
                SELECT b.*
                FROM buses AS b
                WHERE 1=1 {fresh_sql}
            """)

        # True Market Share & HHI computed over ALL operators in selection
        all_ops = con.sql("""
            WITH op_counts AS (
                SELECT operator_ref AS operator, COUNT(*) AS buses
                FROM selected_buses
                GROUP BY operator_ref
            ),
            tot AS (
                SELECT SUM(buses) AS total_buses FROM op_counts
            )
            SELECT
                operator,
                buses,
                ROUND(100.0 * buses / tot.total_buses, 1) AS share_pct,
                (100.0 * buses / tot.total_buses) AS exact_share
            FROM op_counts
            CROSS JOIN tot
            ORDER BY buses DESC
        """).df()

        hhi = int(round((all_ops["exact_share"] ** 2).sum())) if not all_ops.empty else 0
        total_operators = len(all_ops)
        if total_operators > 10:
            top_ops = all_ops.head(9)[["operator", "buses", "share_pct"]].copy()
            top_ops["is_other"] = False
            rest = all_ops.iloc[9:]
            total_buses = float(all_ops["buses"].sum())
            other_buses = int(rest["buses"].sum())
            other_row = pd.DataFrame(
                [
                    {
                        "operator": f"Others ({len(rest)} ops)",
                        "buses": other_buses,
                        "share_pct": round(100.0 * other_buses / total_buses, 1) if total_buses else 0.0,
                        "is_other": True,
                    }
                ]
            )
            operators_df = pd.concat([top_ops, other_row], ignore_index=True)
        else:
            operators_df = all_ops[["operator", "buses", "share_pct"]].copy()
            operators_df["is_other"] = False

        # Single-station lines matched by exact (city, locality, station); bar_total = dep + arr
        if single_station_key is not None:
            sc, sl, ss = single_station_key
            lines_df = con.execute(
                """
                SELECT
                    line_name AS line,
                    COUNT(*) FILTER (
                        WHERE origin_stop = ?
                          AND COALESCE(origin_city, 'Unknown') = ?
                          AND COALESCE(origin_locality, COALESCE(origin_city, 'Unknown')) = ?
                    ) AS departures,
                    COUNT(*) FILTER (
                        WHERE destination_stop = ?
                          AND COALESCE(destination_city, 'Unknown') = ?
                          AND COALESCE(destination_locality, COALESCE(destination_city, 'Unknown')) = ?
                    ) AS arrivals
                FROM selected_buses
                GROUP BY line_name
                HAVING (departures + arrivals) > 0
                ORDER BY (departures + arrivals) DESC
                LIMIT 10
                """,
                [ss, sc, sl, ss, sc, sl],
            ).df()
            if not lines_df.empty:
                lines_df["bar_total"] = lines_df["departures"] + lines_df["arrivals"]
        else:
            lines_df = pd.DataFrame()

        # Route Type Breakdown: excludes unknown cities, disambiguates circular by full hub key,
        # and requires >= 5 km geodesic separation for Inter-city (avoids London-to-borough short hops)
        route_types_df = con.sql("""
            WITH geo AS (
                SELECT
                    origin_city,
                    COALESCE(origin_locality, origin_city) AS origin_loc,
                    origin_stop,
                    destination_city,
                    COALESCE(destination_locality, destination_city) AS dest_loc,
                    destination_stop,
                    CASE
                        WHEN origin_lat IS NOT NULL AND destination_lat IS NOT NULL
                        THEN 2 * 6371.0 * ASIN(LEAST(1.0, SQRT(
                            POWER(SIN(RADIANS(CAST(destination_lat AS DOUBLE) - CAST(origin_lat AS DOUBLE)) / 2), 2)
                            + COS(RADIANS(CAST(origin_lat AS DOUBLE)))
                            * COS(RADIANS(CAST(destination_lat AS DOUBLE)))
                            * POWER(SIN(RADIANS(CAST(destination_lon AS DOUBLE) - CAST(origin_lon AS DOUBLE)) / 2), 2)
                        )))
                        ELSE NULL
                    END AS dist_km
                FROM selected_buses
                WHERE origin_stop IS NOT NULL
                  AND destination_stop IS NOT NULL
                  AND origin_city IS NOT NULL
                  AND destination_city IS NOT NULL
            ),
            categorized AS (
                SELECT
                    CASE
                        WHEN origin_stop = destination_stop
                         AND origin_city = destination_city
                         AND origin_loc = dest_loc
                        THEN 'Circular'
                        WHEN origin_city = destination_city
                          OR COALESCE(dist_km, 0.0) < 5.0
                        THEN 'Intra-city'
                        ELSE 'Inter-city'
                    END AS route_type
                FROM geo
            ),
            counts AS (
                SELECT route_type, COUNT(*) AS buses
                FROM categorized
                GROUP BY route_type
            ),
            tot AS (
                SELECT SUM(buses) AS total_buses FROM counts
            )
            SELECT
                c.route_type,
                CAST(c.buses AS INTEGER) AS buses,
                ROUND(100.0 * c.buses / tot.total_buses, 1) AS share_pct
            FROM counts AS c
            CROSS JOIN tot
            ORDER BY CASE c.route_type
                WHEN 'Inter-city' THEN 1
                WHEN 'Intra-city' THEN 2
                ELSE 3
            END
        """).df()

    return operators_df, hhi, total_operators, lines_df, route_types_df


@st.cache_data(ttl="5m", max_entries=100, refresh_mode="background")
def load_hourly_profile(fresh_only: bool, station_keys=None):
    dep_col = "fresh_departures" if fresh_only else "total_departures"
    arr_col = "fresh_arrivals" if fresh_only else "total_arrivals"

    with duckdb.connect() as con:
        st_rel = con.read_parquet(STATIONS_GLOB)

        if station_keys is not None:
            sel_df = pd.DataFrame(station_keys, columns=["city", "locality", "station"])
            filter_join = """
                JOIN sel_df f
                  ON f.station = s.station
                 AND f.city = COALESCE(s.city, 'Unknown')
                 AND f.locality = COALESCE(s.locality, COALESCE(s.city, 'Unknown'))
            """
        else:
            filter_join = ""

        # LEFT JOIN against ALL snapshot timestamps so hours with 0 buses count as 0 (unbiased average!)
        hourly_df = con.sql(f"""
            WITH all_snaps AS (
                SELECT DISTINCT
                    snapshot_ts,
                    EXTRACT(HOUR FROM (snapshot_ts AT TIME ZONE 'Europe/London')) AS uk_hour
                FROM st_rel
            ),
            per_snapshot AS (
                SELECT
                    s.snapshot_ts,
                    SUM(s.{dep_col} + s.{arr_col}) AS total_buses,
                    SUM(s.{dep_col}) AS departures,
                    SUM(s.{arr_col}) AS arrivals
                FROM st_rel AS s
                {filter_join}
                WHERE s.station_lat IS NOT NULL
                GROUP BY s.snapshot_ts
            )
            SELECT
                CAST(a.uk_hour AS INTEGER) AS uk_hour,
                ROUND(AVG(COALESCE(p.total_buses, 0)), 1) AS avg_buses,
                ROUND(AVG(COALESCE(p.departures, 0)), 1) AS avg_departures,
                ROUND(AVG(COALESCE(p.arrivals, 0)), 1) AS avg_arrivals,
                COUNT(*) AS snapshots
            FROM all_snaps AS a
            LEFT JOIN per_snapshot AS p ON p.snapshot_ts = a.snapshot_ts
            GROUP BY a.uk_hour
            ORDER BY a.uk_hour
        """).df()

    return hourly_df
