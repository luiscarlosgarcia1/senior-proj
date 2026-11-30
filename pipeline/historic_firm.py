"""Canonical displayed Hidalgo 1981 FIRM geometry and its coverage mask."""

import json
from collections.abc import Mapping
from typing import Any

import geopandas as gpd
from hazard_geometry import finish_hazard_frame

from rgv_flood.severity import classify_fema_zone


def historic_firm_frame(source: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Prepare the historic layer identically for display and gap masking."""
    frame = source.copy()
    zone = frame["ZONE_LABEL"] if "ZONE_LABEL" in frame.columns else frame["ZONE"]
    frame["source"] = "Hidalgo County DD No. 1 digitized 1981 FIRM"
    frame["original_category"] = zone.fillna("").astype(str)
    frame["relative_class"] = [
        classify_fema_zone(z) for z in frame["original_category"]
    ]
    return finish_hazard_frame(frame)


def historic_firm_geojson(source: Mapping[str, Any]) -> dict[str, Any]:
    """Build display geometry from the frozen, EPSG:4326 Hidalgo seed payload."""
    frame = gpd.GeoDataFrame.from_features(source["features"], crs=4326)
    frame["geometry"] = frame.geometry.make_valid()
    frame = frame[~frame.geometry.is_empty & frame.geometry.notna()]
    frame["county_slug"] = "hidalgo"
    frame["county"] = "Hidalgo"
    return json.loads(historic_firm_frame(frame).to_json(drop_id=True))
