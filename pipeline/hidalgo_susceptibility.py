"""Build the side-effect-free Hidalgo modeled-susceptibility v2 candidate.

This module deliberately has no database dependency.  It turns three frozen
geometry inputs into a complete county-wide classification; publication is the
separate responsibility of :mod:`modeled_output`.  Historic and contextual
evidence may be recorded with a candidate for audit, but is never consulted
when assigning a class.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from modeled_output import ModelRunAudit
from paths import seed_file
from shapely import get_parts, set_precision
from shapely.geometry import GeometryCollection, mapping, shape
from shapely.ops import unary_union
from susceptibility_evidence import (
    LEARNED_COMPONENT_EVALUATION_REQUIREMENT,
    SUPERVISED_UPGRADE_PREREQUISITES,
    UPGRADE_GUARDRAILS,
    evidence_boundaries,
)

HIDALGO = "hidalgo"
MODEL_VERSION = "hidalgo-susceptibility-v2"
MINIMUM_BOUNDARY_VINTAGE = 2023
MINIMUM_TWDB_VINTAGE = 2025
SOURCE_CONTRACT_KEY = "wayfinder_source_contract"
BOUNDARY_SOURCE = "hidalgo-county-boundary"
TWDB_ONE_PERCENT_SOURCE = "twdb-hidalgo-1in100"
TWDB_POINT_TWO_PERCENT_SOURCE = "twdb-hidalgo-1in500"

# The frozen modeled extents originated from independently rasterized source
# grids.  Their near-coincident edges create tens of thousands of slivers when
# overlaid exactly.  v2 intentionally represents county-scale susceptibility
# on this shared geographic precision grid; it is not an exact boundary copy.
SHARED_PRECISION_GRID_DEGREES = 0.003
MAX_COORDINATE_PAIRS = 100_000
MAX_RELATIVE_AREA_DRIFT = 0.025
MAX_RELATIVE_SOURCE_SYMMETRIC_DIFFERENCE = 0.5


@dataclass(frozen=True)
class FrozenSourceIdentity:
    """The immutable identity of a GeoJSON payload approved for v1."""

    source: str
    vintage: int
    content_digest: str


# These values are deliberately pinned to the checked-in source payloads, not
# calculated when the files are loaded.  Updating a seed is a versioned data
# decision: update this manifest and its regression in the same review.
FROZEN_SOURCE_MANIFEST = (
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
    raise CandidateValidationError(f"{source} is not an approved v1 source")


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
    """Load one seed only after its raw payload matches the v1 manifest."""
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
    """The frozen, county-limited inputs v1 is allowed to classify from."""

    boundary: Mapping[str, Any]
    one_percent_extent: Mapping[str, Any]
    point_two_percent_extent: Mapping[str, Any]
    boundary_vintage: int = 2023
    twdb_vintage: int = 2025
    county: str = HIDALGO
    boundary_is_frozen: bool = True
    extents_are_frozen: bool = True
    extents_are_hidalgo_limited: bool = True


@dataclass(frozen=True)
class SusceptibilityCandidate:
    """A validated, deterministic feature collection ready for publication."""

    audit: ModelRunAudit
    geojson: Mapping[str, Any]
    validation: Mapping[str, Any]


def frozen_hidalgo_inputs(seed_dir: Path | None = None) -> HidalgoSusceptibilityInputs:
    """Load the repository's frozen 2023 boundary and 2025 TWDB inputs."""
    if seed_dir is None:
        boundary = seed_file(HIDALGO, "boundary.geojson")
        one_percent = seed_file(HIDALGO, "twdb-cursory-1in100.geojson")
        point_two_percent = seed_file(HIDALGO, "twdb-cursory-1in500.geojson")
    else:
        boundary = seed_dir / "boundary.geojson"
        one_percent = seed_dir / "twdb-cursory-1in100.geojson"
        point_two_percent = seed_dir / "twdb-cursory-1in500.geojson"
    return HidalgoSusceptibilityInputs(
        boundary=_load_frozen_source(boundary, BOUNDARY_SOURCE),
        one_percent_extent=_load_frozen_source(one_percent, TWDB_ONE_PERCENT_SOURCE),
        point_two_percent_extent=_load_frozen_source(
            point_two_percent, TWDB_POINT_TWO_PERCENT_SOURCE
        ),
    )


def _geometry(value: Mapping[str, Any], label: str):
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
        raise CandidateValidationError("v1 inputs must be limited to Hidalgo County")
    if not inputs.boundary_is_frozen or not inputs.extents_are_frozen:
        raise CandidateValidationError(
            "v1 requires frozen boundary and TWDB extent inputs"
        )
    if not inputs.extents_are_hidalgo_limited:
        raise CandidateValidationError("TWDB extents must be limited to Hidalgo County")
    if inputs.boundary_vintage < MINIMUM_BOUNDARY_VINTAGE:
        raise CandidateValidationError(
            "county boundary is insufficiently vintaged for v1"
        )
    if inputs.twdb_vintage < MINIMUM_TWDB_VINTAGE:
        raise CandidateValidationError("TWDB extent is insufficiently vintaged for v1")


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
        raise CandidateValidationError(f"{label} is insufficiently vintaged for v1")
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


def _classification_inputs(inputs: HidalgoSusceptibilityInputs) -> dict[str, Any]:
    return {
        "county_boundary": _digest(inputs.boundary),
        "twdb_one_percent_extent": _digest(inputs.one_percent_extent),
        "twdb_point_two_percent_extent": _digest(inputs.point_two_percent_extent),
        "boundary_vintage": inputs.boundary_vintage,
        "twdb_vintage": inputs.twdb_vintage,
        "classification_evidence": "TWDB modeled extents only",
    }


def _polygonal_geometry(geometry, label: str):
    """Keep only valid polygonal output from a precision-reduction operation."""
    polygons = [part for part in get_parts(geometry) if part.geom_type == "Polygon"]
    polygonal = unary_union(polygons) if polygons else GeometryCollection()
    if (
        polygonal.is_empty
        or not polygonal.is_valid
        or polygonal.geom_type not in {"Polygon", "MultiPolygon"}
    ):
        raise CandidateValidationError(
            f"{label} cannot be generalized as valid polygonal geometry"
        )
    return polygonal


def _generalize_source(geometry, label: str):
    """Co-register a modeled extent before it participates in the v2 overlay.

    Resetting the precision model after snapping retains the generalized source
    coordinates while letting the exact county boundary remain the partition
    boundary during subsequent overlay operations.
    """
    snapped = set_precision(
        geometry, SHARED_PRECISION_GRID_DEGREES, mode="valid_output"
    )
    return set_precision(_polygonal_geometry(snapped, label), 0)


def _coordinate_pairs(geometry) -> int:
    """Count serialized GeoJSON coordinate pairs without deduplicating rings."""

    def count(value: Any) -> int:
        if isinstance(value[0], (float, int)):
            return 1
        return sum(count(part) for part in value)

    return count(mapping(geometry)["coordinates"])


def _source_area_drift(exact, generalized) -> dict[str, float]:
    """Describe area and footprint movement introduced by source generalization."""
    if exact.area == 0:
        raise CandidateValidationError(
            "exact modeled source extent must retain coverage"
        )
    symmetric_difference_area = exact.symmetric_difference(generalized).area
    return {
        "area_delta": generalized.area - exact.area,
        "relative_area_delta": (generalized.area - exact.area) / exact.area,
        "symmetric_difference_area": symmetric_difference_area,
        "relative_symmetric_difference": symmetric_difference_area / exact.area,
    }


def _build_partitioned_coverage(boundary, one_percent_source, point_two_percent_source):
    """Build and validate v2's generalized countywide susceptibility partition.

    This is the single generation seam for v2 geometry resolution.  It keeps
    snapping, clipping, class precedence, and the source-area comparison
    together so publishers only receive a validated partition.
    """
    exact_high = one_percent_source.intersection(boundary)
    exact_outer = point_two_percent_source.intersection(boundary)

    high = _polygonal_geometry(
        _generalize_source(one_percent_source, "1% annual-chance extent").intersection(
            boundary
        ),
        "1% annual-chance extent",
    )
    outer = _polygonal_geometry(
        _generalize_source(
            point_two_percent_source, "0.2% annual-chance extent"
        ).intersection(boundary),
        "0.2% annual-chance extent",
    )
    moderate = _polygonal_geometry(outer.difference(high), "Moderate susceptibility")
    low = _polygonal_geometry(
        boundary.difference(high).difference(moderate), "Low susceptibility"
    )
    classes = (high, moderate, low)

    if any(geometry.is_empty for geometry in classes):
        raise CandidateValidationError(
            "TWDB extents must leave all three v2 classes with coverage"
        )
    if abs(sum(geometry.area for geometry in classes) - boundary.area) > 1e-12:
        raise CandidateValidationError(
            "generalized susceptibility classes do not cover the Hidalgo boundary"
        )
    if any(
        first.intersection(second).area > 1e-12
        for index, first in enumerate(classes)
        for second in classes[index + 1 :]
    ):
        raise CandidateValidationError("generalized susceptibility classes overlap")

    source_area_drift = {
        "high": _source_area_drift(exact_high, high),
        "point_two_percent": _source_area_drift(exact_outer, outer),
    }
    if any(
        abs(metrics["relative_area_delta"]) > MAX_RELATIVE_AREA_DRIFT
        for metrics in source_area_drift.values()
    ):
        raise CandidateValidationError(
            "generalized susceptibility class area drift exceeds the v2 limit"
        )
    if any(
        metrics["relative_symmetric_difference"]
        > MAX_RELATIVE_SOURCE_SYMMETRIC_DIFFERENCE
        for metrics in source_area_drift.values()
    ):
        raise CandidateValidationError(
            "generalized susceptibility source footprint drift exceeds the v2 limit"
        )
    coordinate_pairs = sum(_coordinate_pairs(geometry) for geometry in classes)
    if coordinate_pairs > MAX_COORDINATE_PAIRS:
        raise CandidateValidationError(
            "generalized susceptibility exceeds the coordinate-pair budget"
        )
    return classes, {
        "shared_precision_grid_degrees": SHARED_PRECISION_GRID_DEGREES,
        "coordinate_pairs": coordinate_pairs,
        "max_coordinate_pairs": MAX_COORDINATE_PAIRS,
        "max_relative_area_drift": MAX_RELATIVE_AREA_DRIFT,
        "max_relative_source_symmetric_difference": MAX_RELATIVE_SOURCE_SYMMETRIC_DIFFERENCE,
        "source_area_drift": source_area_drift,
    }


def build_hidalgo_susceptibility_candidate(
    inputs: HidalgoSusceptibilityInputs,
    *,
    contextual_evidence: Mapping[str, Any] | None = None,
) -> SusceptibilityCandidate:
    """Classify a valid frozen input set as High, Moderate, and Low.

    High is inside the 1% annual-chance extent, Moderate is in the remaining
    0.2% extent, and Low is the rest of Hidalgo County.  Contextual evidence
    is persisted in the audit only; changing it cannot alter any geometry or
    relative class.
    """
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
    boundary = _geometry(inputs.boundary, "county boundary")
    one_percent_source = _geometry(inputs.one_percent_extent, "1% annual-chance extent")
    point_two_percent_source = _geometry(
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
    partition, generalization = _build_partitioned_coverage(
        boundary, one_percent_source, point_two_percent_source
    )
    classes = tuple(
        zip(("High", "Moderate", "Low"), ("high", "moderate", "low"), partition)
    )

    features = [
        {
            "type": "Feature",
            "properties": {
                "county_slug": HIDALGO,
                "county": "Hidalgo",
                "source": "TWDB-anchored modeled flood susceptibility v2",
                "original_category": label,
                "relative_class": relative_class,
            },
            "geometry": mapping(geometry),
        }
        for label, relative_class, geometry in classes
    ]
    contextual_records = dict(contextual_evidence or {})
    evidence_boundary_records = evidence_boundaries(contextual_records)
    validation = {
        "passed": True,
        "checks": (
            "frozen_inputs",
            "verified_source_provenance",
            "valid_polygonal_geometry",
            "hidalgo_clipping",
            "generalized_source_partition",
            "county_coverage",
            "coordinate_budget",
            "area_drift",
        ),
        "classification_evidence": "TWDB modeled extents only",
        "geometry_generalization": generalization,
        "evidence_boundaries": evidence_boundary_records,
        "upgrade_guardrails": UPGRADE_GUARDRAILS,
        "supervised_upgrade_prerequisites": SUPERVISED_UPGRADE_PREREQUISITES,
        "learned_component_evaluation": LEARNED_COMPONENT_EVALUATION_REQUIREMENT,
    }
    audit = ModelRunAudit.create(
        model_version=MODEL_VERSION,
        county=HIDALGO,
        inputs={
            **_classification_inputs(inputs),
            "contextual_evidence": contextual_records,
            "evidence_boundaries": evidence_boundary_records,
        },
        parameters={
            "high": "inside 1% annual-chance extent",
            "moderate": "inside 0.2% annual-chance extent and outside 1% extent",
            "low": "remaining Hidalgo County area",
            "geometry_generalization": {
                "shared_precision_grid_degrees": SHARED_PRECISION_GRID_DEGREES,
                "max_coordinate_pairs": MAX_COORDINATE_PAIRS,
                "max_relative_area_drift": MAX_RELATIVE_AREA_DRIFT,
                "max_relative_source_symmetric_difference": MAX_RELATIVE_SOURCE_SYMMETRIC_DIFFERENCE,
                "method": "shared-grid precision reduction before county partition overlay",
            },
            "upgrade_guardrails": UPGRADE_GUARDRAILS,
        },
        validation=validation,
    )
    return SusceptibilityCandidate(
        audit=audit,
        geojson={"type": "FeatureCollection", "features": features},
        validation=validation,
    )
