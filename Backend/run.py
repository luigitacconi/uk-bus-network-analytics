import duckdb

from clean_db import (
    MIN_EXPECTED_BUSES,
    PARQUET_DIR,
    STOPS_PARQUET,
    build_clean_buses,
    update_fleet_history,
    update_pipeline_runs,
    update_stations_history,
)
from raw_db import get_raw_buses
from stop import carica_stop_parquet


def run_step(name, fn, *args):
    try:
        result = fn(*args)
        print(f"[OK] {name}")
        return result
    except Exception as exc:
        print(f"[ERROR] {name}: {exc}")
        raise


def main():
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)

    if not STOPS_PARQUET.exists():
        run_step("carica_stop_parquet", carica_stop_parquet)

    raw_df = run_step("get_raw_buses", get_raw_buses)
    if len(raw_df) < MIN_EXPECTED_BUSES:
        raise RuntimeError(
            f"Safety abort: BODS returned only {len(raw_df):,} raw buses (expected >= {MIN_EXPECTED_BUSES:,})."
        )

    with duckdb.connect() as con:
        run_step("build_clean_buses", build_clean_buses, con, raw_df)
        run_step("update_fleet_history", update_fleet_history, con)
        run_step("update_stations_history", update_stations_history, con)
        run_step("update_pipeline_runs", update_pipeline_runs, con, len(raw_df))

    print("[DONE] Pipeline completata.")


if __name__ == "__main__":
    main()
