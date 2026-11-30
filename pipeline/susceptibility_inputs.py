"""Frozen source identities and input validation for Hidalgo susceptibility."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paths import seed_file
from shapely.geometry import GeometryCollection, shape
from shapely.ops import unary_union

HIDALGO = "hidalgo"
MINIMUM_BOUNDARY_VINTAGE = 2023
MINIMUM_TWDB_VINTAGE = 2025
SOURCE_CONTRACT_KEY = "wayfinder_source_contract"
BOUNDARY_SOURCE = "hidalgo-county-boundary"
TWDB_ONE_PERCENT_SOURCE = "twdb-hidalgo-1in100"
TWDB_POINT_TWO_PERCENT_SOURCE = "twdb-hidalgo-1in500"
HISTORIC_FIRM_SOURCE = "hcdd1-hidalgo-firm-1981"


@dataclass(frozen=True)
class FrozenSourceIdentity:
    """The immutable identity of a GeoJSON payload approved for v2."""

    source: str
    vintage: int
    content_digest: str


# These values are deliberately pinned to the checked-in source payloads, not
# calculated when the files are loaded.  Updating a seed is a versioned data
# decision: update this manifest and its regression in the same review.
FROZEN_SOURCE_MANIFEST = (
    FrozenSourceIdentity(
        HISTORIC_FIRM_SOURCE,
        1981,
        "sha256:c0c2d70a93692712bb60dc4974c9d61c5dc9dbb7db0c1dde847ef49939d7d895",
    ),
    FrozenSourceIdentity(
        BOUNDARY_SOURCE,
        MINIMUM_BOUNDARY_VINTAGE,
        "sha256:a5c1dcccf209f56119d643308584cd1d2f3da469bde7b966497e7628edbe6e03",
    ),
    FrozenSourceIdentity(
        TWDB_ONE_PERCENT_SOURCE,
        MINIMUM_TWDB_VINTAGE,
        "sha256:b6074b381d9fdf9793b88aa6ad9e5b7bac48cd6120b0d43ab1bb982f806171d0",
    ),
    FrozenSourceIdentity(
        TWDB_POINT_TWO_PERCENT_SOURCE,
        MINIMUM_TWDB_VINTAGE,
        "sha256:c41d808484c8d8bb9f66cc4c8a0fadf0ef16de55e234a19e7341db20f4df0e53",
    ),
)


class CandidateValidationError(ValueError):
    """Frozen inputs cannot support a valid susceptibility candidate."""


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _digest(value: object) -> str:
    return (
        "sha256:" + hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()
    )


def _read_geojson(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _expected_source(source: str) -> FrozenSourceIdentity:
    for identity in FROZEN_SOURCE_MANIFEST:
        if identity.source == source:
            return identity
    raise CandidateValidationError(f"{source} is not an approved v2 source")


def _source_content(value: Mapping[str, Any]) -> dict[str, Any]:
    """Return the GeoJSON payload protected by a source contract."""
    return {key: item for key, item in value.items() if key != SOURCE_CONTRACT_KEY}


def _stamp_source_contract(
    value: Mapping[str, Any], *, source: str, vintage: int
) -> dict[str, Any]:
    """Attach an integrity-checked provenance record to frozen GeoJSON.

    GeoJSON permits foreign members, so the contract travels with the frozen
    document without changing its geometry or feature properties.  The digest
    covers the payload alone, preventing a caller from relabeling altered data
    as a current approved source.
    """
    payload = _source_content(value)
    return {
        **payload,
        SOURCE_CONTRACT_KEY: {
            "source": source,
            "vintage": vintage,
            "content_digest": _digest(payload),
        },
    }


def _load_frozen_source(path: Path, source: str) -> dict[str, Any]:
    """Load one seed only after its raw payload matches the v2 manifest."""
    payload = _read_geojson(path)
    identity = _expected_source(source)
    if _digest(payload) != identity.content_digest:
        raise CandidateValidationError(
            f"{source} does not match the approved frozen source manifest"
        )
    return _stamp_source_contract(
        payload, source=identity.source, vintage=identity.vintage
    )


@dataclass(frozen=True)
class HidalgoSusceptibilityInputs:
    """The frozen, county-limited inputs v2 is allowed to classify from."""

    boundary: Mapping[str, Any]
    one_percent_extent: Mapping[str, Any]
    point_two_percent_extent: Mapping[str, Any]
    historic_firm: Mapping[str, Any]
    boundary_vintage: int = 2023
    twdb_vintage: int = 2025
    county: str = HIDALGO
    boundary_is_frozen: bool = True
    extents_are_frozen: bool = True
    extents_are_hidalgo_limited: bool = True


def frozen_hidalgo_inputs(seed_dir: Path | None = None) -> HidalgoSusceptibilityInputs:
    """Load the repository's frozen 2023 boundary and 2025 TWDB inputs."""
    if seed_dir is None:
        historic_firm = seed_file(HIDALGO, "hcdd1-firm-1981.geojson")
        boundary = seed_file(HIDALGO, "boundary.geojson")
        one_percent = seed_file(HIDALGO, "twdb-cursory-1in100.geojson")
        point_two_percent = seed_file(HIDALGO, "twdb-cursory-1in500.geojson")
    else:
        historic_firm = seed_dir / "hcdd1-firm-1981.geojson"
        boundary = seed_dir / "boundary.geojson"
        one_percent = seed_dir / "twdb-cursory-1in100.geojson"
        point_two_percent = seed_dir / "twdb-cursory-1in500.geojson"
    return HidalgoSusceptibilityInputs(
        historic_firm=_load_frozen_source(historic_firm, HISTORIC_FIRM_SOURCE),
        boundary=_load_frozen_source(boundary, BOUNDARY_SOURCE),
        one_percent_extent=_load_frozen_source(one_percent, TWDB_ONE_PERCENT_SOURCE),
        point_two_percent_extent=_load_frozen_source(
            point_two_percent, TWDB_POINT_TWO_PERCENT_SOURCE
        ),
    )


def read_polygon_geometry(value: Mapping[str, Any], label: str):
    """Read a GeoJSON geometry or collection without repairing invalid data."""
    try:
        if value.get("type") == "FeatureCollection":
            features = value.get("features")
            if not isinstance(features, list) or not features:
                raise CandidateValidationError(f"{label} must contain GeoJSON features")
            geometries = []
            for feature in features:
                if not isinstance(feature, Mapping) or not feature.get("geometry"):
                    raise CandidateValidationError(
                        f"{label} contains a feature without geometry"
                    )
                geometries.append(shape(feature["geometry"]))
            geometry = unary_union(geometries) if geometries else GeometryCollection()
        elif value.get("type") == "Feature":
            geometry = shape(value["geometry"])
        else:
            geometry = shape(value)
    except (KeyError, TypeError, ValueError) as error:
        raise CandidateValidationError(f"{label} is not valid GeoJSON") from error
    if (
        geometry.is_empty
        or not geometry.is_valid
        or geometry.geom_type not in {"Polygon", "MultiPolygon"}
    ):
        raise CandidateValidationError(
            f"{label} must be a non-empty valid polygonal geometry"
        )
    return geometry


def _validate_metadata(inputs: HidalgoSusceptibilityInputs) -> None:
    if inputs.county.casefold() != HIDALGO:
        raise CandidateValidationError("v2 inputs must be limited to Hidalgo County")
    if not inputs.boundary_is_frozen or not inputs.extents_are_frozen:
        raise CandidateValidationError(
            "v2 requires frozen boundary and TWDB extent inputs"
        )
    if not inputs.extents_are_hidalgo_limited:
        raise CandidateValidationError("TWDB extents must be limited to Hidalgo County")
    if inputs.boundary_vintage < MINIMUM_BOUNDARY_VINTAGE:
        raise CandidateValidationError(
            "county boundary is insufficiently vintaged for v2"
        )
    if inputs.twdb_vintage < MINIMUM_TWDB_VINTAGE:
        raise CandidateValidationError("TWDB extent is insufficiently vintaged for v2")


def _validate_source_contract(
    value: Mapping[str, Any], *, expected_source: str, minimum_vintage: int, label: str
) -> None:
    """Verify that input provenance and vintage describe its actual payload."""
    contract = value.get(SOURCE_CONTRACT_KEY)
    if not isinstance(contract, Mapping):
        raise CandidateValidationError(
            f"{label} must provide verified source provenance and vintage"
        )
    identity = _expected_source(expected_source)
    if contract.get("source") != identity.source:
        raise CandidateValidationError(f"{label} has an unapproved source provenance")
    vintage = contract.get("vintage")
    if (
        not isinstance(vintage, int)
        or vintage < minimum_vintage
        or vintage != identity.vintage
    ):
        raise CandidateValidationError(f"{label} is insufficiently vintaged for v2")
    payload_digest = _digest(_source_content(value))
    if contract.get("content_digest") != payload_digest:
        raise CandidateValidationError(
            f"{label} source content does not match its provenance record"
        )
    if payload_digest != identity.content_digest:
        raise CandidateValidationError(
            f"{label} does not match the approved frozen source manifest"
        )


def _validate_hidalgo_extent_source(
    extent: Mapping[str, Any], geometry, boundary, label: str
) -> None:
    """Require both declared county provenance and county-limited geometry.

    The metadata flag on :class:`HidalgoSusceptibilityInputs` describes the
    intended frozen source; it is not enough to establish that an arbitrary
    caller-provided GeoJSON is actually county limited.
    """
    if extent.get("type") != "FeatureCollection" or not extent.get("features"):
        raise CandidateValidationError(
            f"{label} must retain Hidalgo County source metadata"
        )
    for feature in extent["features"]:
        properties = feature.get("properties") or {}
        if str(properties.get("county", "")).casefold() != "hidalgo":
            raise CandidateValidationError(
                f"{label} must be sourced from Hidalgo County"
            )
    if geometry.difference(boundary).area > 1e-12:
        raise CandidateValidationError(
            f"{label} must be limited to the Hidalgo County boundary"
        )


def classification_input_record(inputs: HidalgoSusceptibilityInputs) -> dict[str, Any]:
    return {
        "county_boundary": _digest(inputs.boundary),
        "historic_firm_gap_mask": _digest(inputs.historic_firm),
        "twdb_one_percent_extent": _digest(inputs.one_percent_extent),
        "twdb_point_two_percent_extent": _digest(inputs.point_two_percent_extent),
        "boundary_vintage": inputs.boundary_vintage,
        "twdb_vintage": inputs.twdb_vintage,
        "classification_evidence": "TWDB modeled extents only",
    }


def validated_twdb_geometries(inputs: HidalgoSusceptibilityInputs):
    """Validate the approved input set and return the three TWDB overlay geometries."""
    _validate_metadata(inputs)
    _validate_source_contract(
        inputs.boundary,
        expected_source=BOUNDARY_SOURCE,
        minimum_vintage=MINIMUM_BOUNDARY_VINTAGE,
        label="county boundary",
    )
    _validate_source_contract(
        inputs.one_percent_extent,
        expected_source=TWDB_ONE_PERCENT_SOURCE,
        minimum_vintage=MINIMUM_TWDB_VINTAGE,
        label="1% annual-chance extent",
    )
    _validate_source_contract(
        inputs.point_two_percent_extent,
        expected_source=TWDB_POINT_TWO_PERCENT_SOURCE,
        minimum_vintage=MINIMUM_TWDB_VINTAGE,
        label="0.2% annual-chance extent",
    )
    _validate_source_contract(
        inputs.historic_firm,
        expected_source=HISTORIC_FIRM_SOURCE,
        minimum_vintage=1981,
        label="historic FIRM gap mask",
    )
    boundary = read_polygon_geometry(inputs.boundary, "county boundary")
    one_percent_source = read_polygon_geometry(
        inputs.one_percent_extent, "1% annual-chance extent"
    )
    point_two_percent_source = read_polygon_geometry(
        inputs.point_two_percent_extent, "0.2% annual-chance extent"
    )
    _validate_hidalgo_extent_source(
        inputs.one_percent_extent,
        one_percent_source,
        boundary,
        "1% annual-chance extent",
    )
    _validate_hidalgo_extent_source(
        inputs.point_two_percent_extent,
        point_two_percent_source,
        boundary,
        "0.2% annual-chance extent",
    )
    one_percent = one_percent_source.intersection(boundary)
    point_two_percent = point_two_percent_source.intersection(boundary)
    if one_percent.is_empty or point_two_percent.is_empty:
        raise CandidateValidationError("TWDB extents must cover part of Hidalgo County")
    return boundary, one_percent_source, point_two_percent_source
