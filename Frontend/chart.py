import pandas as pd
import streamlit as st

from data import load_hourly_profile, load_selection_details

# Palette 2 — Claret & Slate (aligned with .streamlit/config.toml)
CLARET = "#7A1C3C"       # Departures, Market Leader, Main Trend, Inter-city
SLATE = "#3D4856"        # Arrivals, Intra-city
WARM_GRAY = "#D6D2CB"    # Other smaller operators (light mode)
OCHRE = "#D97706"        # Circular routes

TREEMAP_PALETTE = [
    "#7A1C3C",  # #1 Leader (Claret)
    "#3D4856",  # #2 Slate
    "#943654",  # #3 Muted Claret
    "#536070",  # #4 Medium Slate
    "#AB546E",  # #5 Rose Claret
    "#6B7888",  # #6 Soft Slate
    "#8592A1",  # #7 Cool Gray-Slate
    "#9BA6B3",  # #8 Light Slate
    "#B1BAC4",  # #9 Pale Slate
    "#C2C9D1",  # #10 Extra Pale Slate
]

ROUTE_COLORS = {
    "Inter-city": CLARET,
    "Intra-city": SLATE,
    "Circular": OCHRE,
}

HHI_HELP = (
    "Herfindahl-Hirschman Index (HHI) measures market concentration on a 0–10,000 scale "
    "(sum of squared operator shares). Antitrust thresholds: "
    "< 1,000 Competitive · 1,000–1,799 Moderately concentrated · 1,800+ Highly concentrated."
)

ROUTE_HELP = (
    "Inter-city: different origin/destination cities at least 5 km apart. "
    "Intra-city: same city or short hops under 5 km. "
    "Circular: starts and ends at the exact same hub (city, locality, station). Excludes buses with unknown cities."
)


def compact_hub_label(station: str, city: str) -> str:
    if not city or city == "Unknown" or city.lower() in station.lower():
        return station
    return f"{station} ({city})"


def hhi_label(hhi: int) -> str:
    if hhi >= 1800:
        return "Highly concentrated"
    if hhi >= 1000:
        return "Moderately concentrated"
    return "Competitive"


def _build_stacked_bar_option(source: pd.DataFrame, category_col: str, x_title: str) -> dict:
    return {
        "dataset": {"source": source},
        "tooltip": {"trigger": "axis", "axisPointer": {"type": "shadow"}, "valueFormatter": "%,d"},
        "legend": {
            "top": 0,
            "right": 0,
            "icon": "roundRect",
            "itemWidth": 10,
            "itemHeight": 10,
            "data": ["Departures", "Arrivals"],
        },
        "grid": {"left": 4, "right": 36, "top": 34, "bottom": 26, "containLabel": True},
        "xAxis": {
            "type": "value",
            "name": x_title,
            "nameLocation": "middle",
            "nameGap": 22,
            "axisLabel": {"formatter": "compact"},
            "splitLine": {"lineStyle": {"opacity": 0.45}},
        },
        "yAxis": {
            "type": "category",
            "axisTick": {"show": False},
            "axisLine": {"show": False},
            "axisLabel": {"width": 135, "overflow": "truncate", "fontSize": 11},
        },
        "series": [
            {
                "name": "Departures",
                "type": "bar",
                "stack": "activity",
                "barMaxWidth": 20,
                "itemStyle": {"color": CLARET, "borderRadius": 0},
                "encode": {"x": "Departures", "y": category_col},
            },
            {
                "name": "Arrivals",
                "type": "bar",
                "stack": "activity",
                "barMaxWidth": 20,
                "itemStyle": {"color": SLATE, "borderRadius": [0, 4, 4, 0]},
                "label": {
                    "show": True,
                    "position": "right",
                    "distance": 6,
                    "formatter": "{@total_lbl}",
                    "fontWeight": 500,
                },
                "encode": {"x": "Arrivals", "y": category_col},
            },
        ],
    }


def _build_treemap_option(operators_df: pd.DataFrame, is_dark: bool) -> dict:
    divider = "#1A1D24" if is_dark else "#FFFFFF"
    other_fill = "#2B303B" if is_dark else WARM_GRAY
    other_text = "#ECEEF2" if is_dark else "#374151"

    nodes = []
    rank_idx = 0
    for row in operators_df.itertuples(index=False):
        if row.is_other:
            fill = other_fill
            txt = other_text
        else:
            fill = TREEMAP_PALETTE[min(rank_idx, len(TREEMAP_PALETTE) - 1)]
            txt = "#FFFFFF" if rank_idx <= 6 else "#1F2937"
            rank_idx += 1

        nodes.append(
            {
                "name": str(row.operator),
                "value": int(row.buses),
                "itemStyle": {"color": fill, "borderRadius": 5},
                "label": {
                    "show": True,
                    "formatter": f"{row.operator}\n{row.share_pct:.1f}%",
                    "color": txt,
                    "textBorderWidth": 0,
                    "fontSize": 12,
                    "fontWeight": 600,
                    "lineHeight": 17,
                },
                "tooltip": {
                    "formatter": f"{row.operator}: {int(row.buses):,} buses ({row.share_pct:.1f}%)"
                },
            }
        )

    return {
        "tooltip": {"trigger": "item"},
        "series": [
            {
                "name": "Operators",
                "type": "treemap",
                "width": "100%",
                "height": "100%",
                "top": 6,
                "bottom": 4,
                "left": 2,
                "right": 2,
                "roam": False,
                "nodeClick": False,
                "breadcrumb": {"show": False},
                "itemStyle": {"borderColor": divider, "borderWidth": 2, "gapWidth": 2},
                "data": nodes,
            }
        ],
    }


def _build_hourly_option(hourly_df: pd.DataFrame, is_dark: bool) -> dict:
    line_color = "#C84B73" if is_dark else CLARET
    all_hours = pd.DataFrame(
        {
            "uk_hour": list(range(24)),
            "Hour": [f"{h:02d}h" for h in range(24)],
        }
    )
    merged = all_hours.merge(hourly_df[["uk_hour", "avg_buses"]], on="uk_hour", how="left")

    peak_idx = int(hourly_df["avg_buses"].idxmax())
    peak_hr = int(hourly_df.loc[peak_idx, "uk_hour"])
    peak_val_raw = int(round(float(hourly_df.loc[peak_idx, "avg_buses"])))
    use_k = peak_val_raw >= 2000

    if use_k:
        merged["Avg Activity"] = (merged["avg_buses"] / 1000.0).round(1)
        peak_plot_val = round(peak_val_raw / 1000.0, 1)
        peak_label = f"{peak_plot_val:.1f}k"
        y_formatter = "{value}k"
        tt_formatter = "%,.1fk"
    else:
        merged["Avg Activity"] = merged["avg_buses"].round(0)
        peak_plot_val = peak_val_raw
        peak_label = f"{peak_val_raw:,}"
        y_formatter = "{value}"
        tt_formatter = "%,d"

    source = merged[["Hour", "Avg Activity"]].copy()
    n_recorded = int(merged["Avg Activity"].notna().sum())

    main_series = {
        "name": "Avg Activity",
        "type": "line",
        "smooth": 0.25,
        "connectNulls": False,
        "showSymbol": n_recorded <= 12,
        "symbolSize": 7,
        "lineStyle": {"width": 2.8, "color": line_color},
        "itemStyle": {"color": line_color},
        "areaStyle": {"color": line_color, "opacity": 0.14},
        "encode": {"x": "Hour", "y": "Avg Activity"},
        "markPoint": {
            "symbol": "circle",
            "symbolSize": 10,
            "itemStyle": {"color": line_color, "borderColor": "#FFFFFF", "borderWidth": 2},
            "label": {
                "show": True,
                "position": "top",
                "distance": 8,
                "formatter": peak_label,
                "color": line_color,
                "textBorderWidth": 0,
                "fontSize": 11,
                "fontWeight": 600,
            },
            "data": [{"coord": [f"{peak_hr:02d}h", peak_plot_val]}],
        },
    }

    return (
        {
            "dataset": {"source": source},
            "tooltip": {
                "trigger": "axis",
                "axisPointer": {"type": "line"},
                "valueFormatter": tt_formatter,
            },
            "grid": {"left": 14, "right": 16, "top": 42, "bottom": 26, "containLabel": True},
            "xAxis": {
                "type": "category",
                "boundaryGap": False,
                "name": "Hour of day (UK)",
                "nameLocation": "middle",
                "nameGap": 22,
                "axisTick": {"show": False},
                "axisLabel": {"interval": "auto", "fontSize": 11},
            },
            "yAxis": {
                "type": "value",
                "name": "Avg Activity",
                "nameLocation": "end",
                "nameGap": 14,
                "nameTextStyle": {"align": "left", "padding": [0, 0, 0, -24]},
                "axisLabel": {"formatter": y_formatter},
                "splitLine": {"lineStyle": {"opacity": 0.45}},
            },
            "series": [main_series],
        },
        peak_hr,
    )


def _build_donut_option(route_types_df: pd.DataFrame) -> dict:
    total_routes = int(route_types_df["buses"].sum())
    pie_data = [
        {
            "name": f"{r.route_type} · {r.share_pct:.1f}%",
            "value": int(r.buses),
            "itemStyle": {"color": ROUTE_COLORS.get(r.route_type, WARM_GRAY)},
            "label": {
                "show": r.share_pct >= 5.0,
                "position": "inside",
                "formatter": f"{round(r.share_pct)}%",
                "color": "#FFFFFF",
                "textBorderWidth": 0,
                "fontWeight": 700,
                "fontSize": 13,
            },
            "tooltip": {"formatter": f"{r.route_type}: {int(r.buses):,} buses ({r.share_pct:.1f}%)"},
        }
        for r in route_types_df.itertuples(index=False)
    ]

    return {
        "tooltip": {"trigger": "item"},
        "legend": {
            "top": 0,
            "left": "center",
            "icon": "circle",
            "itemWidth": 9,
            "itemHeight": 9,
        },
        "title": {
            "text": f"{total_routes:,}",
            "subtext": "Active buses",
            "left": "center",
            "top": "45%",
            "textStyle": {"fontSize": 22, "fontWeight": 650},
            "subtextStyle": {"fontSize": 12},
        },
        "series": [
            {
                "name": "Route type",
                "type": "pie",
                "radius": ["50%", "80%"],
                "center": ["50%", "54%"],
                "padAngle": 2,
                "itemStyle": {"borderRadius": 6},
                "labelLine": {"show": False},
                "data": pie_data,
            }
        ],
    }


def render_charts(view_df, total_stations_count, single_station_key, fresh_only):
    is_dark = st.context.theme.type == "dark"
    station_keys = (
        None
        if len(view_df) == total_stations_count
        else tuple(zip(view_df["city"].tolist(), view_df["locality"].tolist(), view_df["station"].tolist()))
    )

    operators_df, hhi, total_operators, lines_df, route_types_df = load_selection_details(
        fresh_only, station_keys=station_keys, single_station_key=single_station_key
    )
    hourly_df = load_hourly_profile(fresh_only, station_keys=station_keys)

    # --- ROW 1: Chart 1 (Stacked Bar: Hubs/Lines) & Chart 2 (Treemap: Operator Market Share + HHI) ---
    row1_left, row1_right = st.columns(2)

    with row1_left:
        with st.container(border=True, height="stretch"):
            if single_station_key is not None:
                st_title = single_station_key[2]
                st.subheader(f"Top 10 lines — {st_title}", icon=":material/bar_chart:", anchor=False)
                st.caption("Busiest lines at this hub, split into departures and arrivals.")
                if not lines_df.empty:
                    ordered = lines_df.iloc[::-1].copy()
                    source = pd.DataFrame(
                        {
                            "Line": "Line " + ordered["line"].astype(str),
                            "Departures": ordered["departures"].astype(int),
                            "Arrivals": ordered["arrivals"].astype(int),
                            "total_lbl": [f"{int(v):,}" for v in ordered["bar_total"]],
                        }
                    )
                    top_line = str(lines_df["line"].iloc[0])
                    st.echarts_chart(
                        _build_stacked_bar_option(source, "Line", "Activity"),
                        height=360,
                        renderer="svg",
                        alt=f"Top 10 bus lines at {st_title} by departures and arrivals, led by Line {top_line}.",
                    )
                else:
                    st.info("No line data for this station.")
            else:
                st.subheader("Top 10 bus hubs", icon=":material/bar_chart:", anchor=False)
                st.caption("Highest-volume stations by departures and arrivals.")
                top_df = view_df.head(10).copy()
                top_df["Hub"] = [
                    compact_hub_label(str(r.station), str(r.city))
                    for r in top_df.itertuples(index=False)
                ]
                ordered = top_df.iloc[::-1]
                source = pd.DataFrame(
                    {
                        "Hub": ordered["Hub"].tolist(),
                        "Departures": ordered["departures"].astype(int).tolist(),
                        "Arrivals": ordered["arrivals"].astype(int).tolist(),
                        "total_lbl": [f"{int(v):,}" for v in ordered["activity"]],
                    }
                )
                leader_hub = str(top_df["Hub"].iloc[0])
                st.echarts_chart(
                    _build_stacked_bar_option(source, "Hub", "Total Activity"),
                    height=360,
                    renderer="svg",
                    alt=f"Top 10 busiest bus hubs by departures and arrivals, led by {leader_hub}.",
                )

    with row1_right:
        with st.container(border=True, height="stretch"):
            st.subheader(
                "Operator market share",
                icon=":material/grid_view:",
                help=HHI_HELP,
                anchor=False,
            )
            if not operators_df.empty:
                op_word = "operator" if total_operators == 1 else "operators"
                st.caption(f"{total_operators} active {op_word} · {hhi_label(hhi)} market · HHI {hhi:,}")
                top_op = str(operators_df["operator"].iloc[0])
                top_share = float(operators_df["share_pct"].iloc[0])
                st.echarts_chart(
                    _build_treemap_option(operators_df, is_dark),
                    height=360,
                    renderer="svg",
                    alt=(
                        f"Operator market share across {total_operators} active {op_word} "
                        f"({hhi_label(hhi)}, HHI {hhi:,}), led by {top_op} at {top_share:.1f}%."
                    ),
                )
            else:
                st.info("No operator data for this selection.")

    # --- ROW 2: Chart 3 (Area Line: Hourly Profile) & Chart 4 (Donut: Route Type Breakdown) ---
    row2_left, row2_right = st.columns(2)

    with row2_left:
        with st.container(border=True, height="stretch"):
            st.subheader("Average traffic by hour of day", icon=":material/schedule:", anchor=False)
            if not hourly_df.empty:
                hourly_caption = (
                    "Hourly average in UK local time · hover any hour for exact values."
                    if fresh_only
                    else "Hourly average in UK local time · includes parked vehicles (last 24h GPS)."
                )
                st.caption(hourly_caption)
                hourly_option, peak_hr = _build_hourly_option(hourly_df, is_dark)
                st.echarts_chart(
                    hourly_option,
                    height=360,
                    renderer="svg",
                    alt=f"Average hourly bus activity in UK local time, peaking around {peak_hr:02d}:00.",
                )
            else:
                st.info("No hourly history available for this selection yet.")

    with row2_right:
        with st.container(border=True, height="stretch"):
            st.subheader(
                "Route type breakdown",
                icon=":material/donut_large:",
                help=ROUTE_HELP,
                anchor=False,
            )
            if not route_types_df.empty:
                st.caption("Share of active routes connecting different cities, local hubs, or circular loops.")
                total_routes = int(route_types_df["buses"].sum())
                summary_parts = ", ".join(
                    f"{r.route_type} {r.share_pct:.1f}%" for r in route_types_df.itertuples(index=False)
                )
                st.echarts_chart(
                    _build_donut_option(route_types_df),
                    height=360,
                    renderer="svg",
                    alt=f"Route type split across {total_routes:,} active routes: {summary_parts}.",
                )
            else:
                st.info("No route data for this selection.")
