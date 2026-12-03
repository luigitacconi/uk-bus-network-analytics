from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

NAPTAN_URL = "https://naptan.api.dft.gov.uk/v1/access-nodes?dataFormat=CSV"

PATH = Path(__file__).absolute().parent.parent
CSV = PATH / "CSV" / "Stops.csv"
PARQUET_DIR = PATH / "Parquet"
STOPS_PARQUET = PARQUET_DIR / "stops_lookup.parquet"

COLS = [
    "ATCOCode",
    "CommonName",
    "Street",
    "LocalityName",
    "ParentLocalityName",
    "Town",
    "Status",
    "Easting",
    "Northing",
    "Latitude",
    "Longitude",
]


def osgb36_to_wgs84(easting: np.ndarray, northing: np.ndarray):
    """Vectorized Ordnance Survey OSGB36 (Easting/Northing) -> WGS84 (lat, lon) via Helmert transform."""
    a, b = 6377563.396, 6356256.909
    f0 = 0.9996012717
    lat0, lon0 = np.radians(49.0), np.radians(-2.0)
    n0, e0 = -100000.0, 400000.0
    e2 = 1.0 - (b * b) / (a * a)
    n = (a - b) / (a + b)
    n2, n3 = n * n, n * n * n

    lat = lat0 + (northing - n0) / (a * f0)
    for _ in range(5):
        m = (
            b
            * f0
            * (
                (1.0 + n + 1.25 * n2 + 1.25 * n3) * (lat - lat0)
                - (3.0 * n + 3.0 * n2 + 2.625 * n3) * np.sin(lat - lat0) * np.cos(lat + lat0)
                + (1.875 * n2 + 1.875 * n3) * np.sin(2.0 * (lat - lat0)) * np.cos(2.0 * (lat + lat0))
                - (35.0 / 24.0) * n3 * np.sin(3.0 * (lat - lat0)) * np.cos(3.0 * (lat + lat0))
            )
        )
        lat = lat + (northing - n0 - m) / (a * f0)

    sin_lat, cos_lat, tan_lat = np.sin(lat), np.cos(lat), np.tan(lat)
    nu = a * f0 / np.sqrt(1.0 - e2 * sin_lat * sin_lat)
    rho = a * f0 * (1.0 - e2) / np.power(1.0 - e2 * sin_lat * sin_lat, 1.5)
    eta2 = nu / rho - 1.0

    sec_lat = 1.0 / cos_lat
    vii = tan_lat / (2.0 * rho * nu)
    viii = tan_lat / (24.0 * rho * nu**3) * (5.0 + 3.0 * tan_lat**2 + eta2 - 9.0 * tan_lat**2 * eta2)
    ix = tan_lat / (720.0 * rho * nu**5) * (61.0 + 90.0 * tan_lat**2 + 45.0 * tan_lat**4)
    x = sec_lat / nu
    xi = sec_lat / (6.0 * nu**3) * (nu / rho + 2.0 * tan_lat**2)
    xii = sec_lat / (120.0 * nu**5) * (5.0 + 28.0 * tan_lat**2 + 24.0 * tan_lat**4)

    de = easting - e0
    lat_osgb = lat - vii * de**2 + viii * de**4 - ix * de**6
    lon_osgb = lon0 + x * de - xi * de**3 + xii * de**5

    # Helmert 7-parameter transform OSGB36 -> WGS84
    sin_la, cos_la = np.sin(lat_osgb), np.cos(lat_osgb)
    sin_lo, cos_lo = np.sin(lon_osgb), np.cos(lon_osgb)
    nu1 = a / np.sqrt(1.0 - e2 * sin_la**2)
    x1 = nu1 * cos_la * cos_lo
    y1 = nu1 * cos_la * sin_lo
    z1 = (1.0 - e2) * nu1 * sin_la

    tx, ty, tz = 446.448, -125.157, 542.060
    s = -20.4894e-6
    rx = np.radians(0.1502 / 3600.0)
    ry = np.radians(0.2470 / 3600.0)
    rz = np.radians(0.8421 / 3600.0)

    x2 = tx + (1.0 + s) * x1 - rz * y1 + ry * z1
    y2 = ty + rz * x1 + (1.0 + s) * y1 - rx * z1
    z2 = tz - ry * x1 + rx * y1 + (1.0 + s) * z1

    a2, b2 = 6378137.0, 6356752.3141
    e2_wgs = 1.0 - (b2 * b2) / (a2 * a2)
    p = np.hypot(x2, y2)
    lat_wgs = np.arctan2(z2, p * (1.0 - e2_wgs))
    for _ in range(5):
        nu2 = a2 / np.sqrt(1.0 - e2_wgs * np.sin(lat_wgs) ** 2)
        lat_wgs = np.arctan2(z2 + e2_wgs * nu2 * np.sin(lat_wgs), p)
    lon_wgs = np.arctan2(y2, x2)

    return np.round(np.degrees(lat_wgs), 6), np.round(np.degrees(lon_wgs), 6)


def carica_stop_parquet():
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)
    source = CSV if CSV.exists() else NAPTAN_URL
    df = pd.read_csv(source, usecols=COLS, dtype=str)

    # Fill missing Lat/Lon from official OSGB36 Easting/Northing (recovers Norwich, Cambridge, Peterborough, etc.)
    lat_num = pd.to_numeric(df["Latitude"], errors="coerce")
    lon_num = pd.to_numeric(df["Longitude"], errors="coerce")
    east_num = pd.to_numeric(df["Easting"], errors="coerce")
    north_num = pd.to_numeric(df["Northing"], errors="coerce")

    need_fill = (lat_num.isna() | lon_num.isna()) & east_num.notna() & north_num.notna() & (east_num > 0) & (north_num > 0)
    if need_fill.any():
        calc_lat, calc_lon = osgb36_to_wgs84(east_num[need_fill].to_numpy(), north_num[need_fill].to_numpy())
        lat_num.loc[need_fill] = calc_lat
        lon_num.loc[need_fill] = calc_lon

    df["Latitude"] = lat_num
    df["Longitude"] = lon_num

    with duckdb.connect() as conn:
        risultato = conn.sql("""
            WITH base AS (
                SELECT
                    TRIM(ATCOCode) AS ATCOCode,
                    REGEXP_REPLACE(TRIM(CommonName), '\\s+', ' ', 'g') AS CommonName,
                    CASE
                        WHEN Street IS NULL OR LOWER(TRIM(Street)) IN (
                            '', '-', '--', '---', 'n/a', 'none', 'not known',
                            'unknown', 'not applicable', 'unnamed', 'unnamed road'
                        )
                        THEN NULL
                        ELSE REGEXP_REPLACE(TRIM(Street), '\\s+', ' ', 'g')
                    END AS StreetRaw,
                    REGEXP_REPLACE(TRIM(LocalityName), '\\s+', ' ', 'g') AS LocalityName,
                    REGEXP_REPLACE(TRIM(ParentLocalityName), '\\s+', ' ', 'g') AS ParentLocalityName,
                    REGEXP_REPLACE(TRIM(Town), '\\s+', ' ', 'g') AS Town,
                    LOWER(TRIM(Status)) AS Status,
                    TRY_CAST(Latitude AS DECIMAL(9,6)) AS Latitude,
                    TRY_CAST(Longitude AS DECIMAL(9,6)) AS Longitude
                FROM df
            )
            SELECT
                ATCOCode,
                CommonName,
                CASE
                    WHEN StreetRaw IS NOT NULL AND StreetRaw = UPPER(StreetRaw) AND LENGTH(StreetRaw) > 3
                    THEN list_aggregate(
                        list_transform(
                            string_split(LOWER(StreetRaw), ' '),
                            lambda w: UPPER(w[1]) || w[2:]
                        ),
                        'string_agg', ' '
                    )
                    ELSE StreetRaw
                END AS Street,
                LocalityName,
                ParentLocalityName,
                Town,
                Status,
                Latitude,
                Longitude
            FROM base
        """)
        risultato.write_parquet(str(STOPS_PARQUET), compression="zstd")


if __name__ == "__main__":
    carica_stop_parquet()
    print("[OK] carica_stop_parquet")
