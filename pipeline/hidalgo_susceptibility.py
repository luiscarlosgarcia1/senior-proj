"""Build TWDB susceptibility only in Hidalgo's historic FIRM coverage gaps.

The historic layer determines where to publish; TWDB extents alone determine
High, Moderate, and Low within those gaps. Candidate generation has no database
dependency and contextual evidence remains audit-only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from hazard_geometry import TOLERANCE_REGULATORY
from historic_firm import historic_firm_geojson
from modeled_output import ModelRunAudit
from shapely import get_parts, set_precision
from shapely.geometry import GeometryCollection, mapping
from shapely.ops import unary_union
from susceptibility_evidence import (
    LEARNED_COMPONENT_EVALUATION_REQUIREMENT,
    SUPERVISED_UPGRADE_PREREQUISITES,
    UPGRADE_GUARDRAILS,
    evidence_boundaries,
)
from susceptibility_inputs import (
    HIDALGO,
    CandidateValidationError,
    HidalgoSusceptibilityInputs,
    classification_input_record,
    read_polygon_geometry,
    validated_twdb_geometries,
)

MODEL_VERSION = "hidalgo-susceptibility-v2"
# TWDB's independently rasterized extents create many tiny overlay slivers.
# Keep the existing v2 shared-grid generalization before applying the FIRM mask.
SHARED_PRECISION_GRID_DEGREES = 0.003
MAX_COORDINATE_PAIRS = 100_000
MAX_RELATIVE_AREA_DRIFT = 0.025
MAX_RELATIVE_SOURCE_SYMMETRIC_DIFFERENCE = 0.5


@dataclass(frozen=True)
class SusceptibilityCandidate:
    """A validated, deterministic feature collection ready for publication."""

    audit: ModelRunAudit
    geojson: Mapping[str, Any]
    validation: Mapping[str, Any]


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
    0.2% extent, and Low is the remaining gap area. Publication is clipped to
    holes in the displayed historic FIRM coverage, including county areas
    outside its polygons; historic zone labels do not assign model classes.
    Contextual evidence is persisted in the audit only; changing it cannot alter any geometry or
    relative class.
    """
    boundary, one_percent_source, point_two_percent_source = validated_twdb_geometries(
        inputs
    )
    partition, generalization = _build_partitioned_coverage(
        boundary, one_percent_source, point_two_percent_source
    )
    historic = read_polygon_geometry(
        historic_firm_geojson(inputs.historic_firm), "historic FIRM"
    )
    gaps = boundary.difference(historic)
    partition = tuple(
        _polygonal_geometry(geometry.intersection(gaps), "historic FIRM gap class")
        for geometry in partition
    )
    coverage = unary_union(partition)
    if coverage.symmetric_difference(gaps).area > 1e-12:
        raise CandidateValidationError(
            "susceptibility does not fill historic FIRM gaps"
        )
    if coverage.intersection(historic).area > 1e-12:
        raise CandidateValidationError("susceptibility overlaps historic FIRM coverage")
    generalization["coordinate_pairs"] = sum(_coordinate_pairs(g) for g in partition)
    if generalization["coordinate_pairs"] > MAX_COORDINATE_PAIRS:
        raise CandidateValidationError(
            "gap susceptibility exceeds the coordinate-pair budget"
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
    evidence_boundary_records["historic_firm_coverage_mask"] = {
        "records": ("Hidalgo historic flood zones (1981 FIRM)",),
        "role": "publication coverage mask only",
        "permitted_use": "exclude displayed historic polygons from modeled output",
        "prohibited_use": (
            "assign susceptibility classes",
            "predictive training truth",
        ),
    }
    validation = {
        "passed": True,
        "checks": (
            "frozen_inputs",
            "verified_source_provenance",
            "valid_polygonal_geometry",
            "hidalgo_clipping",
            "generalized_source_partition",
            "historic_firm_gap_coverage",
            "historic_firm_nonoverlap",
            "coordinate_budget",
            "area_drift",
        ),
        "classification_evidence": "TWDB modeled extents only",
        "geometry_generalization": generalization,
        "publication_scope": {
            "method": "Hidalgo boundary minus displayed historic FIRM polygon coverage",
            "historic_firm_role": "coverage mask only; never class labels or training truth",
            "historic_coverage_area": boundary.intersection(historic).area,
            "gap_area": gaps.area,
        },
        "evidence_boundaries": evidence_boundary_records,
        "upgrade_guardrails": UPGRADE_GUARDRAILS,
        "supervised_upgrade_prerequisites": SUPERVISED_UPGRADE_PREREQUISITES,
        "learned_component_evaluation": LEARNED_COMPONENT_EVALUATION_REQUIREMENT,
    }
    audit = ModelRunAudit.create(
        model_version=MODEL_VERSION,
        county=HIDALGO,
        inputs={
            **classification_input_record(inputs),
            "contextual_evidence": contextual_records,
            "evidence_boundaries": evidence_boundary_records,
        },
        parameters={
            "high": "inside 1% annual-chance extent",
            "moderate": "inside 0.2% annual-chance extent and outside 1% extent",
            "low": "remaining area within historic FIRM gaps",
            "publication_scope": "historic FIRM coverage gaps only",
            "historic_firm_display_tolerance_degrees": TOLERANCE_REGULATORY,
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
