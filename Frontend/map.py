import html

import folium
import pandas as pd
import streamlit as st
from folium.plugins import Draw, FastMarkerCluster
from streamlit_folium import st_folium

# 6 fixed traffic tiers (min_buses, label, hex_color)
TRAFFIC_TIERS = [
    (1, "1–6 buses", "#38bdf8"),
    (7, "7–25 buses", "#22c55e"),
    (26, "26–59 buses", "#eab308"),
    (60, "60–149 buses", "#f97316"),
    (150, "150–335 buses", "#dc2626"),
    (336, "336+ buses", "#111827"),
]


def render_legend(mean_activity: float):
    items_html = "".join(
        f"<span style='display:inline-flex;align-items:center;margin-right:14px;font-size:13px;'>"
        f"<span style='width:11px;height:11px;border-radius:50%;background:{col};display:inline-block;"
        f"margin-right:6px;border:1.5px solid #fff;box-shadow:0 0 2px rgba(0,0,0,0.45);'></span>{label}</span>"
        for _, label, col in TRAFFIC_TIERS
    )
    mean_badge = f"<span style='font-size:12px;opacity:0.72;'>National avg: {mean_activity:.1f} activity/station</span>"
    st.html(
        f"<div style='display:flex;flex-wrap:wrap;align-items:center;gap:4px 0;margin:0;'>"
        f"{items_html}{mean_badge}</div>"
    )
    st.info(
        "**Select stations on the map:** click the **square icon** in the top-left corner and drag a box "
        "around one or more hubs to filter the dashboard and charts below. Click the **trash icon** to clear."
    )


def filter_by_rectangles(df: pd.DataFrame, drawings: list) -> pd.DataFrame:
    mask = pd.Series(False, index=df.index)
    for feat in drawings:
        geom = feat.get("geometry") or {}
        if geom.get("type") != "Polygon":
            continue
        coords = geom.get("coordinates") or []
        if not coords or not coords[0]:
            continue
        ring = coords[0]
        lons = [pt[0] for pt in ring]
        lats = [pt[1] for pt in ring]
        mask |= (
            (df["lat"] >= min(lats))
            & (df["lat"] <= max(lats))
            & (df["lon"] >= min(lons))
            & (df["lon"] <= max(lons))
        )
    return df[mask]


def render_map(stations_all, filtered, selected_cities, selected_streets, selected_stations_sb):
    is_dark = st.context.theme.type == "dark"
    tt_bg = "#1A1D24" if is_dark else "#FFFFFF"
    tt_border = "#2A2E38" if is_dark else "#E5E2DC"
    tt_title = "#ECEEF2" if is_dark else "#1F2937"
    tt_muted = "#9CA3AF" if is_dark else "#6B7280"
    tt_accent = "#E07A9B" if is_dark else "#7A1C3C"
    tt_divider = "#2A2E38" if is_dark else "#ECEAE4"

    all_valid = stations_all.dropna(subset=["lat", "lon"])
    min_lat = float(all_valid["lat"].min()) - 0.50
    max_lat = float(all_valid["lat"].max()) + 0.50
    min_lon = float(all_valid["lon"].min()) - 0.60
    max_lon = float(all_valid["lon"].max()) + 0.60

    mean_activity = float(all_valid["activity"].mean())
    map_df = filtered.dropna(subset=["lat", "lon"]).copy()

    if len(selected_stations_sb) == 1:
        focus = map_df.iloc[0]
        base_lat, base_lon, base_zoom = float(focus["lat"]), float(focus["lon"]), 12
    elif selected_cities or selected_streets or selected_stations_sb:
        base_lat, base_lon = float(map_df["lat"].mean()), float(map_df["lon"].mean())
        lat_span = float(map_df["lat"].max() - map_df["lat"].min())
        base_zoom = 11 if lat_span < 0.35 else (9 if lat_span < 1.2 else 7)
    else:
        base_lat = (min_lat + max_lat) / 2.0
        base_lon = (min_lon + max_lon) / 2.0
        base_zoom = 6

    m = folium.Map(
        location=[base_lat, base_lon],
        zoom_start=base_zoom,
        min_zoom=6,
        min_lat=min_lat,
        max_lat=max_lat,
        min_lon=min_lon,
        max_lon=max_lon,
        max_bounds=True,
        tiles="OpenStreetMap",
    )

    # Editorial card styling for Leaflet station tooltips (matches Claret & Slate dashboard theme)
    tooltip_css = f"""
    <style>
        .leaflet-tooltip.hub-tooltip {{
            background: {tt_bg};
            border: 1px solid {tt_border};
            border-radius: 10px;
            box-shadow: 0 8px 22px rgba(15, 23, 42, 0.16);
            padding: 10px 13px;
            color: {tt_title};
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            min-width: 215px;
            opacity: 1 !important;
        }}
        .leaflet-tooltip.hub-tooltip::before {{
            display: none;
        }}
        .hub-tt-head {{
            display: flex;
            align-items: center;
            gap: 7px;
            font-size: 13.5px;
            font-weight: 600;
            color: {tt_title};
            line-height: 1.25;
        }}
        .hub-tt-dot {{
            width: 9px;
            height: 9px;
            border-radius: 50%;
            flex-shrink: 0;
            box-shadow: 0 0 0 1.5px {tt_bg}, 0 0 0 2.5px rgba(0,0,0,0.18);
        }}
        .hub-tt-sub {{
            font-size: 11.5px;
            color: {tt_muted};
            margin-top: 3px;
            padding-left: 16px;
        }}
        .hub-tt-grid {{
            display: flex;
            gap: 16px;
            margin-top: 9px;
            padding-top: 8px;
            border-top: 1px solid {tt_divider};
        }}
        .hub-tt-kpi {{
            display: flex;
            flex-direction: column;
        }}
        .hub-tt-lbl {{
            font-size: 9.5px;
            font-weight: 600;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            color: {tt_muted};
        }}
        .hub-tt-val {{
            font-size: 14px;
            font-weight: 700;
            font-variant-numeric: tabular-nums;
            color: {tt_title};
            line-height: 1.25;
            margin-top: 1px;
        }}
        .hub-tt-val.accent {{
            color: {tt_accent};
        }}
        .hub-tt-split {{
            font-size: 11px;
            font-weight: 400;
            color: {tt_muted};
            margin-left: 3px;
        }}
    </style>
    """
    m.get_root().header.add_child(folium.Element(tooltip_css))

    marker_callback = """
    function(row) {
        var act = row[2];
        var col = "#38bdf8";
        if (act >= 336) col = "#111827";
        else if (act >= 150) col = "#dc2626";
        else if (act >= 60) col = "#f97316";
        else if (act >= 26) col = "#eab308";
        else if (act >= 7) col = "#22c55e";
        var size = Math.max(10, Math.min(18, Math.round(Math.pow(act, 0.35) * 2.5 + 8)));
        var icon = L.divIcon({
            html: '<div data-act="' + act + '" style="background:' + col + ';width:' + size + 'px;height:' + size
                + 'px;border-radius:50%;border:2px solid #ffffff;box-shadow:0 1px 4px rgba(0,0,0,0.45);"></div>',
            className: 'station-dot',
            iconSize: [size, size],
            iconAnchor: [size / 2, size / 2]
        });
        var marker = L.marker(new L.LatLng(row[0], row[1]), {icon: icon});
        var sub = row[4];
        if (row[5] && row[5] !== 'Not listed' && row[3].toLowerCase().indexOf(row[5].toLowerCase()) === -1) {
            sub = sub + ' · ' + row[5];
        }
        var ttHtml =
            '<div class="hub-tt-head">'
            + '<span class="hub-tt-dot" style="background:' + col + ';"></span>'
            + '<span>' + row[3] + '</span>'
            + '</div>'
            + '<div class="hub-tt-sub">' + sub + '</div>'
            + '<div class="hub-tt-grid">'
            +   '<div class="hub-tt-kpi">'
            +     '<span class="hub-tt-lbl">Activity</span>'
            +     '<span class="hub-tt-val accent">' + act + '<span class="hub-tt-split">(' + row[6] + ' dep / ' + row[7] + ' arr)</span></span>'
            +   '</div>'
            +   '<div class="hub-tt-kpi">'
            +     '<span class="hub-tt-lbl">Lines</span>'
            +     '<span class="hub-tt-val">' + row[8] + '</span>'
            +   '</div>'
            +   '<div class="hub-tt-kpi">'
            +     '<span class="hub-tt-lbl">Operators</span>'
            +     '<span class="hub-tt-val">' + row[9] + '</span>'
            +   '</div>'
            + '</div>';
        marker.bindTooltip(ttHtml, {className: 'hub-tooltip', direction: 'top', offset: [0, -8]});
        return marker;
    }
    """

    cluster_js = """
    function(cluster) {
        var markers = cluster.getAllChildMarkers();
        var sum = 0;
        for (var i = 0; i < markers.length; i++) {
            var html = markers[i].options.icon.options.html || "";
            var match = html.match(/data-act="(\\d+)"/);
            sum += match ? parseInt(match[1], 10) : 0;
        }
        var avg = markers.length > 0 ? sum / markers.length : 0;
        var color = "#38bdf8";
        var textColor = "#111827";
        if (avg >= 336) { color = "#111827"; textColor = "#ffffff"; }
        else if (avg >= 150) { color = "#dc2626"; textColor = "#ffffff"; }
        else if (avg >= 60) { color = "#f97316"; textColor = "#ffffff"; }
        else if (avg >= 26) { color = "#eab308"; textColor = "#111827"; }
        else if (avg >= 7) { color = "#22c55e"; textColor = "#111827"; }
        var count = cluster.getChildCount();
        var size = count < 10 ? 24 : (count < 50 ? 28 : (count < 200 ? 34 : 40));
        return L.divIcon({
            html: '<div style="background:' + color + ';width:' + size + 'px;height:' + size + 'px;'
                + 'line-height:' + size + 'px;border-radius:50%;color:' + textColor + ';font-weight:700;font-size:12px;'
                + 'text-align:center;border:2.5px solid #ffffff;box-shadow:0 2px 6px rgba(0,0,0,0.35);">'
                + count + '</div>',
            className: 'traffic-cluster',
            iconSize: L.point(size, size)
        });
    }
    """

    rows_data = [
        [
            float(r.lat),
            float(r.lon),
            int(r.activity),
            html.escape(str(r.station)),
            html.escape(f"{r.locality}, {r.city}" if r.locality != r.city else str(r.city)),
            html.escape(str(r.street)),
            int(r.departures),
            int(r.arrivals),
            int(r.active_lines),
            int(r.active_operators),
        ]
        for r in map_df.itertuples(index=False)
    ]

    FastMarkerCluster(
        data=rows_data,
        callback=marker_callback,
        icon_create_function=cluster_js,
        options={
            "spiderfyOnMaxZoom": True,
            "showCoverageOnHover": False,
            "zoomToBoundsOnClick": True,
            "maxClusterRadius": 35,
            "disableClusteringAtZoom": 12,
        },
    ).add_to(m)

    Draw(
        export=False,
        position="topleft",
        draw_options={
            "polyline": False,
            "polygon": False,
            "circle": False,
            "circlemarker": False,
            "marker": False,
            "rectangle": True,
        },
        edit_options={"edit": False, "remove": True},
    ).add_to(m)

    with st.container(border=True):
        render_legend(mean_activity)
        map_state = st_folium(
            m,
            key="uk_stations_map",
            height=540,
            use_container_width=True,
            returned_objects=["all_drawings"],
        )

    drawings = (map_state.get("all_drawings") or []) if map_state else []

    if drawings:
        in_boxes = filter_by_rectangles(map_df, drawings)
        if not in_boxes.empty:
            view_df = in_boxes
        else:
            st.warning(
                "No stations inside the drawn rectangle. Draw another box or delete it with the trash icon.",
                icon=":material/info:",
            )
            view_df = map_df
    else:
        view_df = map_df

    single_station_key = None
    if len(view_df) == 1:
        r0 = view_df.iloc[0]
        single_station_key = (str(r0["city"]), str(r0["locality"]), str(r0["station"]))

    return view_df, single_station_key
