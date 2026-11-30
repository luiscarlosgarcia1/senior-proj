"""Pipeline: deterministic, bounded Hidalgo susceptibility v2 candidate."""

import copy
import json
from dataclasses import replace

import pytest
from build_layers import build_hidalgo_firm
from hidalgo_susceptibility import (
    build_hidalgo_susceptibility_candidate,
)
from shapely.geometry import shape
from shapely.ops import unary_union
from susceptibility_inputs import (
    SOURCE_CONTRACT_KEY,
    TWDB_ONE_PERCENT_SOURCE,
    TWDB_POINT_TWO_PERCENT_SOURCE,
    CandidateValidationError,
    _stamp_source_contract,
    frozen_hidalgo_inputs,
)


def _feature_collection(*polygons):
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"county": "Hidalgo"},
                "geometry": polygon,
            }
            for polygon in polygons
        ],
    }


def _polygon(*coordinates):
    return {"type": "Polygon", "coordinates": [[*coordinates, coordinates[0]]]}


def _inputs():
    return frozen_hidalgo_inputs()


def _coordinate_pairs(geometry):
    coordinates = geometry["coordinates"]

    def count(value):
        if isinstance(value[0], (float, int)):
            return 1
        return sum(count(item) for item in value)

    return count(coordinates)


def test_frozen_inputs_build_a_budgeted_generalized_partition_with_recorded_drift():
    candidate = build_hidalgo_susceptibility_candidate(_inputs())

    assert candidate.audit.model_version == "hidalgo-susceptibility-v2"
    assert (
        sum(
            _coordinate_pairs(feature["geometry"])
            for feature in candidate.geojson["features"]
        )
        <= 100_000
    )
    assert (
        candidate.validation["geometry_generalization"]["coordinate_pairs"] <= 100_000
    )
    assert (
        candidate.audit.parameters["geometry_generalization"][
            "shared_precision_grid_degrees"
        ]
        == 0.003
    )
    assert set(
        candidate.validation["geometry_generalization"]["source_area_drift"]
    ) == {"high", "point_two_percent"}
    assert all(
        "relative_symmetric_difference" in metrics
        for metrics in candidate.validation["geometry_generalization"][
            "source_area_drift"
        ].values()
    )


def test_candidate_fills_only_displayed_historic_firm_gaps_with_disjoint_classes():
    candidate = build_hidalgo_susceptibility_candidate(_inputs())
    features = candidate.geojson["features"]
    assert [feature["properties"]["relative_class"] for feature in features] == [
        "high",
        "moderate",
        "low",
    ]
    geometries = [shape(feature["geometry"]) for feature in features]
    assert all(
        first.intersection(second).area <= 1e-12
        for index, first in enumerate(geometries)
        for second in geometries[index + 1 :]
    )
    boundary = shape(_inputs().boundary["features"][0]["geometry"])
    # Use the actual map-layer builder as an independent coverage reference.
    historic_features = json.loads(build_hidalgo_firm().geojson)["features"]
    historic = unary_union([shape(f["geometry"]) for f in historic_features])
    coverage = unary_union(geometries)
    assert coverage.intersection(historic).area <= 1e-12
    assert coverage.symmetric_difference(boundary.difference(historic)).area <= 1e-12
    assert coverage.area < boundary.area
    assert "historic_firm_gap_mask" in candidate.audit.inputs
    assert candidate.audit.parameters["publication_scope"] == "historic FIRM coverage gaps only"
    assert candidate.validation["publication_scope"]["gap_area"] == pytest.approx(coverage.area)


def test_same_frozen_inputs_have_the_same_candidate_and_run_identity():
    first = build_hidalgo_susceptibility_candidate(_inputs())
    second = build_hidalgo_susceptibility_candidate(copy.deepcopy(_inputs()))
    assert first.geojson == second.geojson
    assert (first.audit.run_id, first.audit.fingerprint) == (
        second.audit.run_id,
        second.audit.fingerprint,
    )


def test_checked_in_frozen_hidalgo_inputs_build_a_complete_deterministic_candidate():
    """The shipped TWDB edge mismatch still yields the declared v2 partition."""
    inputs = frozen_hidalgo_inputs()
    first = build_hidalgo_susceptibility_candidate(inputs)

    features = first.geojson["features"]
    assert [feature["properties"]["relative_class"] for feature in features] == [
        "high",
        "moderate",
        "low",
    ]
    assert "generalized_source_partition" in first.validation["checks"]

    # The candidate's own county-coverage validation is part of this build;
    # avoid re-running expensive overlays across the same 90k edge fragments.
    assert first.validation["passed"] is True


def test_frozen_loader_rejects_altered_seed_payload(tmp_path):
    """Seed paths cannot mint approval for changed or older-looking content."""
    pristine = frozen_hidalgo_inputs()
    source_dir = tmp_path / "hidalgo"
    source_dir.mkdir()
    filenames = {
        "hcdd1-firm-1981.geojson": pristine.historic_firm,
        "boundary.geojson": pristine.boundary,
        "twdb-cursory-1in100.geojson": pristine.one_percent_extent,
        "twdb-cursory-1in500.geojson": pristine.point_two_percent_extent,
    }
    for filename, payload in filenames.items():
        payload = {
            key: value for key, value in payload.items() if key != SOURCE_CONTRACT_KEY
        }
        (source_dir / filename).write_text(json.dumps(payload), encoding="utf-8")

    altered_boundary = json.loads(
        (source_dir / "boundary.geojson").read_text(encoding="utf-8")
    )
    altered_boundary["features"][0]["properties"]["vintage"] = "2010"
    (source_dir / "boundary.geojson").write_text(
        json.dumps(altered_boundary), encoding="utf-8"
    )

    with pytest.raises(
        CandidateValidationError, match="approved frozen source manifest"
    ):
        frozen_hidalgo_inputs(source_dir)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda inputs: replace(inputs, boundary_is_frozen=False), "frozen"),
        (lambda inputs: replace(inputs, twdb_vintage=2024), "vintaged"),
        (lambda inputs: replace(inputs, extents_are_hidalgo_limited=False), "limited"),
    ],
)
def test_invalid_metadata_fails_before_a_candidate_is_created(change, message):
    with pytest.raises(CandidateValidationError, match=message):
        build_hidalgo_susceptibility_candidate(change(_inputs()))


def test_non_nested_or_noncovering_extents_are_rejected():
    inputs = _inputs()
    object.__setattr__(
        inputs,
        "one_percent_extent",
        _stamp_source_contract(
            _feature_collection(_polygon((8, 8), (9, 8), (9, 9), (8, 9))),
            source=TWDB_ONE_PERCENT_SOURCE,
            vintage=2025,
        ),
    )
    with pytest.raises(
        CandidateValidationError, match="approved frozen source manifest"
    ):
        build_hidalgo_susceptibility_candidate(inputs)

    inputs = _inputs()
    outside = _feature_collection(_polygon((20, 20), (21, 20), (21, 21), (20, 21)))
    object.__setattr__(
        inputs,
        "one_percent_extent",
        _stamp_source_contract(outside, source=TWDB_ONE_PERCENT_SOURCE, vintage=2025),
    )
    object.__setattr__(
        inputs,
        "point_two_percent_extent",
        _stamp_source_contract(
            outside, source=TWDB_POINT_TWO_PERCENT_SOURCE, vintage=2025
        ),
    )
    with pytest.raises(
        CandidateValidationError, match="approved frozen source manifest"
    ):
        build_hidalgo_susceptibility_candidate(inputs)


def test_non_hidalgo_wide_extent_is_rejected_even_when_the_default_limit_flag_is_true():
    statewide_extent = _feature_collection(
        _polygon((-10, -10), (20, -10), (20, 20), (-10, 20))
    )
    inputs = replace(
        _inputs(),
        one_percent_extent=_stamp_source_contract(
            statewide_extent, source=TWDB_ONE_PERCENT_SOURCE, vintage=2025
        ),
        point_two_percent_extent=_stamp_source_contract(
            statewide_extent, source=TWDB_POINT_TWO_PERCENT_SOURCE, vintage=2025
        ),
    )
    assert inputs.extents_are_hidalgo_limited is True

    with pytest.raises(
        CandidateValidationError, match="approved frozen source manifest"
    ):
        build_hidalgo_susceptibility_candidate(inputs)


def test_extent_with_a_missing_feature_geometry_is_rejected():
    inputs = _inputs()
    malformed_extent = copy.deepcopy(inputs.one_percent_extent)
    malformed_extent["features"].append(
        {"type": "Feature", "properties": {"county": "Hidalgo"}, "geometry": None}
    )
    inputs = replace(
        inputs,
        one_percent_extent=_stamp_source_contract(
            malformed_extent, source=TWDB_ONE_PERCENT_SOURCE, vintage=2025
        ),
    )

    with pytest.raises(
        CandidateValidationError, match="approved frozen source manifest"
    ):
        build_hidalgo_susceptibility_candidate(inputs)


@pytest.mark.parametrize("contract_change", ["remove", "old"])
def test_unversioned_or_old_source_cannot_pass_through_input_defaults(contract_change):
    """The defaults are supplemental metadata, never evidence of source vintage."""
    inputs = _inputs()
    extent = copy.deepcopy(inputs.one_percent_extent)
    if contract_change == "remove":
        del extent[SOURCE_CONTRACT_KEY]
    else:
        extent[SOURCE_CONTRACT_KEY]["vintage"] = 2024
    inputs = replace(inputs, one_percent_extent=extent)

    with pytest.raises(
        CandidateValidationError, match="provenance and vintage|insufficiently vintaged"
    ):
        build_hidalgo_susceptibility_candidate(inputs)


def test_contextual_evidence_is_audit_only_and_cannot_change_classes():
    without_context = build_hidalgo_susceptibility_candidate(_inputs())
    with_context = build_hidalgo_susceptibility_candidate(
        _inputs(),
        contextual_evidence={"historic_firm": "1981", "reports": ["2018 flood"]},
    )
    assert with_context.geojson == without_context.geojson
    assert with_context.audit.inputs["contextual_evidence"]["historic_firm"] == "1981"


def test_audit_distinguishes_classification_context_and_historic_diagnostics():
    candidate = build_hidalgo_susceptibility_candidate(
        _inputs(),
        contextual_evidence={
            "drainage": ["county drainage inventory"],
            "infrastructure": ["pump station inventory"],
            "historic_firm": ["1981 FIRM"],
            "historical_flood": ["2018 community flood account"],
            "mapped_events": ["2018 mapped flood extent"],
            "reports": ["community flood report"],
        },
    )

    boundaries = candidate.audit.inputs["evidence_boundaries"]
    assert boundaries["twdb_classification_inputs"]["role"] == "classification input"
    assert boundaries["contextual_drainage"]["role"] == "audit context only"
    assert boundaries["contextual_infrastructure"]["role"] == "audit context only"
    assert boundaries["reports"]["role"] == "audit context only"
    assert boundaries["historic_firm"]["role"] == "historic-concordance diagnostic only"
    assert boundaries["contextual_historical_flood"]["role"] == "audit context only"
    assert boundaries["mapped_events"]["role"] == "historical-agreement diagnostic only"
    assert boundaries["contextual_historical_flood"]["records"] == [
        "2018 community flood account"
    ]
    assert boundaries["mapped_events"]["records"] == ["2018 mapped flood extent"]
    assert "predictive training truth" in boundaries["historic_firm"]["prohibited_use"]
    assert "predictive accuracy" in boundaries["mapped_events"]["prohibited_use"]


def test_audit_records_the_required_supervised_upgrade_guardrails():
    candidate = build_hidalgo_susceptibility_candidate(_inputs())
    prerequisites = candidate.audit.validation["supervised_upgrade_prerequisites"]

    assert prerequisites == (
        "authoritative terrain and flow inputs",
        "current land-cover or imperviousness inputs",
        "relevant authoritative asset data",
        "documented input semantics and licensing",
        "independent spatially explicit holdouts",
    )
    assert candidate.audit.validation["learned_component_evaluation"] == (
        "Report spatially blocked and event-held-out results."
    )
