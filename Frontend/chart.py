import plotly.graph_objects as go
import streamlit as st

from data import load_hourly_profile, load_selection_details

# Palette 2 — Claret & Slate (Financial Times / Economist style)
CLARET = "#7A1C3C"       # Primary (Departures, Market Leader, Main Trend, Inter-city)
SLATE = "#3D4856"        # Secondary (Arrivals, Intra-city)
WARM_GRAY = "#D6D2CB"    # Neutral (Other smaller operators)
OCHRE = "#D97706"        # Accent (Circular routes)

# Harmonized Claret-to-Slate steps for Treemap operator blocks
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

# Clean magazine-style static charts: no modebar toolbar, no hover popups, no accidental zoom
PLOT_CONFIG = {"displayModeBar": False, "staticPlot": True}

HHI_HELP = (
    "Herfindahl-Hirschman Index (HHI) measures market concentration on a 0–10,000 scale "
    "(sum of squared operator shares). Antitrust thresholds: "
    "< 1,000 Competitive · 1,000–1,799 Moderately concentrated · 1,800+ Highly concentrated."
)

ROUTE_HELP = (
    "Inter-city: origin and destination are in different cities. "
    "Intra-city: different hubs within the same city. "
    "Circular: route starts and ends at the same hub."
)


def get_theme_tokens():
    is_dark = st.context.theme.type == "dark"
    return {
        "is_dark": is_dark,
        "text": "#ECEEF2" if is_dark else "#1F2937",
        "muted": "#9CA3AF" if is_dark else "#6B7280",
        "grid": "#2A2E38" if is_dark else "#E5E7EB",
        "divider": "#1A1D24" if is_dark else "#FFFFFF",
        "other_tile": "#2B303B" if is_dark else WARM_GRAY,
        "other_text": "#ECEEF2" if is_dark else "#374151",
        "line_fill": "rgba(200, 75, 115, 0.18)" if is_dark else "rgba(122, 28, 60, 0.12)",
        "line_color": "#C84B73" if is_dark else CLARET,
    }


def style_fig(fig, tokens, height=360):
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=38, t=12, b=10),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color=tokens["text"], size=12),
        hovermode=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, title=None),
    )
    fig.update_xaxes(showgrid=True, gridcolor=tokens["grid"], zeroline=False)
    fig.update_yaxes(showgrid=False)
    return fig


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


def render_charts(view_df, total_stations_count, single_station_key, fresh_only):
    tokens = get_theme_tokens()
    station_keys = (
        None
        if len(view_df) == total_stations_count
        else tuple(zip(view_df["city"].tolist(), view_df["locality"].tolist(), view_df["station"].tolist()))
    )

    operators_df, hhi, total_operators, lines_df, route_types_df = load_selection_details(
        fresh_only, station_keys=station_keys, single_station_key=single_station_key
    )
    hourly_df, _ = load_hourly_profile(fresh_only, station_keys=station_keys)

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
                    ordered["line_label"] = "Line " + ordered["line"].astype(str)
                    fig1 = go.Figure()
                    fig1.add_trace(
                        go.Bar(
                            x=ordered["departures"],
                            y=ordered["line_label"],
                            name="Departures",
                            orientation="h",
                            marker_color=CLARET,
                        )
                    )
                    fig1.add_trace(
                        go.Bar(
                            x=ordered["arrivals"],
                            y=ordered["line_label"],
                            name="Arrivals",
                            orientation="h",
                            marker_color=SLATE,
                            text=[f" {v:,}" for v in ordered["bar_total"]],
                            textposition="outside",
                        )
                    )
                    fig1.update_layout(barmode="stack")
                    fig1.update_xaxes(title="Activity", range=[0, float(ordered["bar_total"].max()) * 1.18])
                    fig1.update_yaxes(
                        type="category",
                        categoryorder="array",
                        categoryarray=ordered["line_label"].tolist(),
                    )
                    top_line = str(lines_df["line"].iloc[0])
                    st.plotly_chart(
                        style_fig(fig1, tokens, height=360),
                        width="stretch",
                        config=PLOT_CONFIG,
                        alt=f"Top 10 bus lines at {st_title} by departures and arrivals, led by Line {top_line}.",
                    )
                else:
                    st.info("No line data for this station.")
            else:
                st.subheader("Top 10 bus hubs", icon=":material/bar_chart:", anchor=False)
                st.caption("Highest-volume stations by departures and arrivals.")
                top_df = view_df.head(10).copy()
                top_df["label"] = [
                    compact_hub_label(str(r.station), str(r.city))
                    for r in top_df.itertuples(index=False)
                ]
                ordered = top_df.iloc[::-1]
                fig1 = go.Figure()
                fig1.add_trace(
                    go.Bar(
                        x=ordered["departures"],
                        y=ordered["label"],
                        name="Departures",
                        orientation="h",
                        marker_color=CLARET,
                    )
                )
                fig1.add_trace(
                    go.Bar(
                        x=ordered["arrivals"],
                        y=ordered["label"],
                        name="Arrivals",
                        orientation="h",
                        marker_color=SLATE,
                        text=[f" {v:,}" for v in ordered["activity"]],
                        textposition="outside",
                    )
                )
                fig1.update_layout(barmode="stack")
                fig1.update_xaxes(title="Total Activity", range=[0, float(ordered["activity"].max()) * 1.18])
                fig1.update_yaxes(
                    type="category",
                    categoryorder="array",
                    categoryarray=ordered["label"].tolist(),
                )
                leader_hub = str(top_df["label"].iloc[0])
                st.plotly_chart(
                    style_fig(fig1, tokens, height=360),
                    width="stretch",
                    config=PLOT_CONFIG,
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

                tile_colors = []
                text_colors = []
                rank_idx = 0
                for row in operators_df.itertuples(index=False):
                    if row.is_other:
                        tile_colors.append(tokens["other_tile"])
                        text_colors.append(tokens["other_text"])
                    else:
                        color = TREEMAP_PALETTE[min(rank_idx, len(TREEMAP_PALETTE) - 1)]
                        tile_colors.append(color)
                        text_colors.append("#FFFFFF" if rank_idx <= 6 else "#1F2937")
                        rank_idx += 1

                fig2 = go.Figure(
                    go.Treemap(
                        labels=operators_df["operator"],
                        parents=[""] * len(operators_df),
                        values=operators_df["buses"],
                        customdata=operators_df["share_pct"],
                        texttemplate="<b>%{label}</b><br>%{customdata:.1f}%",
                        textposition="middle center",
                        textfont=dict(size=13, color=text_colors),
                        marker=dict(
                            colors=tile_colors,
                            cornerradius=5,
                            line=dict(width=2, color=tokens["divider"]),
                        ),
                        tiling=dict(packing="squarify", pad=2),
                        pathbar=dict(visible=False),
                    )
                )
                fig2.update_layout(
                    height=360,
                    margin=dict(l=4, r=4, t=12, b=8),
                    paper_bgcolor="rgba(0,0,0,0)",
                    font=dict(color=tokens["text"], size=12),
                    hovermode=False,
                )
                top_op = str(operators_df["operator"].iloc[0])
                top_share = float(operators_df["share_pct"].iloc[0])
                st.plotly_chart(
                    fig2,
                    width="stretch",
                    config=PLOT_CONFIG,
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
                n_hours = len(hourly_df)
                st.caption("Hourly average in UK local time.")

                hourly_df = hourly_df.copy()
                fig3 = go.Figure()
                fig3.add_trace(
                    go.Scatter(
                        x=hourly_df["uk_hour"],
                        y=hourly_df["avg_buses"],
                        mode="lines+markers+text" if n_hours <= 12 else "lines+markers",
                        name="Total Activity",
                        line=dict(color=tokens["line_color"], width=3),
                        marker=dict(size=8, color=tokens["line_color"], line=dict(color=tokens["divider"], width=1.5)),
                        text=[f"{int(round(v)):,}" for v in hourly_df["avg_buses"]],
                        textposition="top center",
                        fill="tozeroy",
                        fillcolor=tokens["line_fill"],
                    )
                )
                fig3.update_xaxes(
                    title="Hour of Day",
                    range=[-0.5, 23.5],
                    tickmode="array",
                    tickvals=[0, 3, 6, 9, 12, 15, 18, 21, 23],
                    ticktext=["00:00", "03:00", "06:00", "09:00", "12:00", "15:00", "18:00", "21:00", "23:00"],
                )
                max_y = max(1.0, float(hourly_df["avg_buses"].max()))
                fig3.update_yaxes(
                    title="Avg Activity",
                    range=[0, max_y * 1.22],
                    showgrid=True,
                    gridcolor=tokens["grid"],
                )
                peak_idx = int(hourly_df["avg_buses"].idxmax())
                peak_hr = int(hourly_df.loc[peak_idx, "uk_hour"])
                st.plotly_chart(
                    style_fig(fig3, tokens, height=360),
                    width="stretch",
                    config=PLOT_CONFIG,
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
                donut_labels = [
                    f"{r.route_type} · {r.share_pct:.1f}%"
                    for r in route_types_df.itertuples(index=False)
                ]
                donut_colors = [
                    ROUTE_COLORS.get(r.route_type, WARM_GRAY)
                    for r in route_types_df.itertuples(index=False)
                ]

                fig4 = go.Figure(
                    go.Pie(
                        labels=donut_labels,
                        values=route_types_df["buses"],
                        hole=0.58,
                        sort=False,
                        direction="clockwise",
                        marker=dict(colors=donut_colors, line=dict(color=tokens["divider"], width=2.5)),
                        textinfo="percent",
                        texttemplate="<b>%{percent:.0%}</b>",
                        textposition="inside",
                        insidetextorientation="horizontal",
                        textfont=dict(size=13, color="#FFFFFF"),
                    )
                )
                fig4.update_layout(
                    height=360,
                    margin=dict(l=10, r=10, t=24, b=16),
                    paper_bgcolor="rgba(0,0,0,0)",
                    font=dict(color=tokens["text"], size=12),
                    hovermode=False,
                    legend=dict(
                        orientation="h",
                        yanchor="bottom",
                        y=1.02,
                        xanchor="center",
                        x=0.5,
                        title=None,
                    ),
                    annotations=[
                        dict(
                            text=(
                                f"<b>{total_routes:,}</b><br>"
                                f"<span style='font-size:12px;color:{tokens['muted']}'>Active routes</span>"
                            ),
                            x=0.5,
                            y=0.5,
                            font=dict(size=22, color=tokens["text"]),
                            showarrow=False,
                        )
                    ],
                )
                summary_parts = ", ".join(
                    f"{r.route_type} {r.share_pct:.1f}%" for r in route_types_df.itertuples(index=False)
                )
                st.plotly_chart(
                    fig4,
                    width="stretch",
                    config=PLOT_CONFIG,
                    alt=f"Route type split across {total_routes:,} active routes: {summary_parts}.",
                )
            else:
                st.info("No route data for this selection.")
