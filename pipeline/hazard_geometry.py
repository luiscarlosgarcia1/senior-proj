"""Canonical dissolve and display simplification for hazard polygons."""

import geopandas as gpd

# Regulatory/reference boundaries retain ~33 m detail; modeled extents are
# contextual and use a coarser display tolerance.
TOLERANCE_REGULATORY = 0.0003
TOLERANCE_MODELED = 0.0015
DISSOLVE_COLS = [
    "county_slug",
    "county",
    "source",
    "original_category",
    "relative_class",
]


def finish_hazard_frame(
    frame: gpd.GeoDataFrame, tolerance: float = TOLERANCE_REGULATORY
) -> gpd.GeoDataFrame:
    """Dissolve each hazard category and simplify its displayed boundary."""
    columns = [column for column in DISSOLVE_COLS if column in frame.columns]
    frame = frame[[*columns, "geometry"]].dissolve(by=columns, as_index=False)
    frame["geometry"] = frame.geometry.simplify(tolerance, preserve_topology=True)
    return frame[~frame.geometry.is_empty & frame.geometry.notna()]
