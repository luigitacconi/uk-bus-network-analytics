import io
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

import pandas as pd

URL = "https://data.bus-data.dft.gov.uk/avl/download/bulk_archive"
NS = {"s": "http://www.siri.org.uk/siri"}


def download_siri_xml(url=URL, max_attempts=3):
    req = urllib.request.Request(url, headers={"User-Agent": "uk-bus-explorer/0.1"})
    last_err = None
    for attempt in range(1, max_attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw_zip = resp.read()
            with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
                xml_name = zf.namelist()[0]
                return zf.read(xml_name)
        except Exception as exc:
            last_err = exc
            if attempt < max_attempts:
                wait_s = 5 * (3 ** (attempt - 1))  # 5s, 15s
                print(f"[WARN] BODS download attempt {attempt}/{max_attempts} failed ({exc}); retrying in {wait_s}s...")
                time.sleep(wait_s)
    raise RuntimeError(f"BODS download failed after {max_attempts} attempts: {last_err}") from last_err


def parse_siri_xml(xml_bytes):
    root = ET.fromstring(xml_bytes)
    rows = []

    for act in root.findall(".//s:VehicleActivity", NS):
        mvj = act.find("s:MonitoredVehicleJourney", NS)
        if mvj is None:
            continue

        rows.append({
            "recorded_at": act.findtext("s:RecordedAtTime", namespaces=NS),
            "valid_until": act.findtext("s:ValidUntilTime", namespaces=NS),
            "operator_ref": mvj.findtext("s:OperatorRef", namespaces=NS),
            "line_ref": mvj.findtext("s:LineRef", namespaces=NS),
            "line_name": mvj.findtext("s:PublishedLineName", namespaces=NS),
            "direction": mvj.findtext("s:DirectionRef", namespaces=NS),
            "origin_name": mvj.findtext("s:OriginName", namespaces=NS),
            "destination_name": mvj.findtext("s:DestinationName", namespaces=NS),
            "origin_ref": mvj.findtext("s:OriginRef", namespaces=NS),
            "destination_ref": mvj.findtext("s:DestinationRef", namespaces=NS),
            "origin_aimed_departure": mvj.findtext("s:OriginAimedDepartureTime", namespaces=NS),
            "destination_aimed_arrival": mvj.findtext("s:DestinationAimedArrivalTime", namespaces=NS),
            "vehicle_ref": mvj.findtext("s:VehicleRef", namespaces=NS),
            "bearing": mvj.findtext("s:Bearing", namespaces=NS),
            "latitude": mvj.findtext("s:VehicleLocation/s:Latitude", namespaces=NS),
            "longitude": mvj.findtext("s:VehicleLocation/s:Longitude", namespaces=NS),
        })

    return pd.DataFrame(rows)


def get_raw_buses():
    xml_bytes = download_siri_xml(URL)
    return parse_siri_xml(xml_bytes)
