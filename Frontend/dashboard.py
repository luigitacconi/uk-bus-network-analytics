import streamlit as st


def render_dashboard(view_df):
    valid_arr = int(view_df["valid_arrivals_hist"].sum())
    on_time_arr = int(view_df["on_time_hist"].sum())
    on_schedule_kpi = f"{(100.0 * on_time_arr / valid_arr):.1f}%" if valid_arr > 0 else "N/A"

    exp = st.expander(
        "Dashboard",
        expanded=True,
        icon=":material/dashboard:",
        on_change="rerun",
    )
    if exp.open:
        with exp:
            with st.grid(6, min_column_width=145, gap="small"):
                st.metric("Stations", f"{len(view_df):,}", border=True, height="stretch")
                st.metric(
                    "Total activity",
                    f"{int(view_df['activity'].sum()):,}",
                    border=True,
                    height="stretch",
                    help="Total station trip-ends: Departures + Arrivals across selected hubs",
                )
                st.metric(
                    "Departures",
                    f"{int(view_df['departures'].sum()):,}",
                    border=True,
                    height="stretch",
                )
                st.metric(
                    "Arrivals",
                    f"{int(view_df['arrivals'].sum()):,}",
                    border=True,
                    height="stretch",
                )
                st.metric(
                    "Max lines",
                    f"{int(view_df['active_lines'].max()):,}",
                    border=True,
                    height="stretch",
                )
                st.metric(
                    "Not overdue (+5m)",
                    on_schedule_kpi,
                    border=True,
                    height="stretch",
                    help=(
                        "Share of tracked non-stale buses not running >5 min past scheduled "
                        "terminus arrival (includes buses still en route; rolling 12-month history)"
                    ),
                )

            cols = [
                "city", "locality", "station", "street", "departures", "arrivals",
                "activity", "active_lines", "active_operators", "punctuality_pct",
            ]
            st.dataframe(
                view_df[cols],
                key="stations_table",
                width="stretch",
                hide_index=True,
                alt=(
                    "Bus station hubs table showing departures, arrivals, total activity, "
                    "active lines, operators, and on-schedule percentages."
                ),
                column_config={
                    "city": st.column_config.TextColumn("City / District"),
                    "locality": st.column_config.TextColumn("Locality"),
                    "station": st.column_config.TextColumn("Station / Hub"),
                    "street": st.column_config.TextColumn("Street"),
                    "departures": st.column_config.NumberColumn(
                        "Departures", help="Buses departing from this station", format="%d"
                    ),
                    "arrivals": st.column_config.NumberColumn(
                        "Arrivals", help="Buses heading to this station", format="%d"
                    ),
                    "activity": st.column_config.NumberColumn(
                        "Total Activity", help="Departures + Arrivals", format="%d"
                    ),
                    "active_lines": st.column_config.NumberColumn(
                        "Active Lines", help="Distinct bus lines serving this hub", format="%d"
                    ),
                    "active_operators": st.column_config.NumberColumn(
                        "Operators", help="Distinct bus operators serving this hub", format="%d"
                    ),
                    "punctuality_pct": st.column_config.NumberColumn(
                        "Not Overdue %",
                        help=(
                            "Share of tracked non-stale buses not running >5 min past scheduled "
                            "terminus arrival (includes buses still en route; rolling 12-month history)"
                        ),
                        format="%.1f%%",
                    ),
                },
            )
