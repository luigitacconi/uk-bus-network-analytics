import streamlit as st

from chart import render_charts
from dashboard import render_dashboard
from data import load_latest_stations
from map import render_map

TRAFFIC_OPTIONS = {
    "All stations": 1,
    "7+ buses": 7,
    "26+ buses": 26,
    "60+ buses": 60,
    "150+ buses": 150,
    "336+ buses": 336,
}

st.set_page_config(
    page_title="England & Wales bus station hubs",
    page_icon=":material/directions_bus:",
    layout="wide",
)


def reset_filters() -> None:
    st.session_state["active_only"] = True
    st.session_state["traffic"] = "All stations"
    st.session_state["cities"] = []
    st.session_state["streets"] = []
    st.session_state["stations"] = []


st.title(
    "England & Wales bus network — Station hubs",
    icon=":material/directions_bus:",
    anchor=False,
)

# --- Sidebar Filters (URL-synced for shareable views) ---
with st.sidebar:
    st.header("Filters", icon=":material/tune:", anchor=False)
    fresh_only = st.toggle(
        "Active buses only",
        value=True,
        key="active_only",
        bind="query-params",
        help=(
            "Filters to buses with a GPS ping within the last 5 minutes. "
            "The UK BODS feed also retains vehicles whose last GPS update is up to 24h old (e.g. parked at depots)."
        ),
    )

stations_all = load_latest_stations(fresh_only)
if stations_all.empty:
    st.warning("No station data found in Parquet/history_stations/.")
    st.stop()

snapshot_label = str(stations_all["snapshot_uk_label"].iloc[0])
recorded_days = int(stations_all["recorded_days"].iloc[0])
day_word = "day" if recorded_days == 1 else "days"
st.caption(f"Latest snapshot: {snapshot_label} · {recorded_days} {day_word} recorded · Source: UK DfT BODS & NaPTAN")

with st.sidebar:
    selected_traffic = st.selectbox(
        "Minimum traffic threshold",
        list(TRAFFIC_OPTIONS.keys()),
        key="traffic",
        bind="query-params",
    )
    min_traffic = TRAFFIC_OPTIONS[selected_traffic]
    df_traffic = stations_all[stations_all["activity"] >= min_traffic].copy()

    city_options = sorted(df_traffic.loc[df_traffic["city"] != "Unknown", "city"].unique().tolist())
    selected_cities = st.multiselect(
        "Cities",
        city_options,
        key="cities",
        bind="query-params",
        placeholder="All cities",
    )
    df_city = df_traffic if not selected_cities else df_traffic[df_traffic["city"].isin(selected_cities)]

    street_options = sorted(df_city.loc[df_city["street"] != "Not listed", "street"].unique().tolist())
    selected_streets = st.multiselect(
        "Streets",
        street_options,
        key="streets",
        bind="query-params",
        placeholder="All streets",
    )
    df_street = df_city if not selected_streets else df_city[df_city["street"].isin(selected_streets)].copy()

    # Disambiguate station picker with locality/city so "Bus Station" never mixes 130 cities
    df_street = df_street.copy()
    df_street["station_picker"] = [
        f"{r.station} — {r.locality}, {r.city}" if r.locality != r.city else f"{r.station} — {r.city}"
        for r in df_street.itertuples(index=False)
    ]
    station_options = df_street["station_picker"].drop_duplicates().tolist()
    selected_stations_sb = st.multiselect(
        "Stations",
        station_options,
        key="stations",
        bind="query-params",
        placeholder="All stations",
    )
    filtered = df_street if not selected_stations_sb else df_street[df_street["station_picker"].isin(selected_stations_sb)]
    filtered = filtered.copy()

    has_active_filters = (
        (not fresh_only)
        or selected_traffic != "All stations"
        or bool(selected_cities)
        or bool(selected_streets)
        or bool(selected_stations_sb)
    )
    st.space("small")
    st.button(
        "Reset filters",
        icon=":material/restart_alt:",
        width="stretch",
        disabled=not has_active_filters,
        on_click=reset_filters,
    )

if filtered.empty:
    st.info("No stations match the current filters. Try lowering the traffic threshold or resetting filters.")
    st.stop()

# --- 3 Synchronized Views ---
view_df, single_station_key = render_map(
    stations_all, filtered, selected_cities, selected_streets, selected_stations_sb
)

render_dashboard(view_df)
render_charts(
    view_df,
    len(stations_all),
    single_station_key,
    fresh_only,
)
