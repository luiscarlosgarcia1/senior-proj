"""Modeled classes fill white historic-map gaps without reclassifying zones."""

import copy
from dataclasses import replace

import pytest
import susceptibility_inputs as sources
from hidalgo_susceptibility import build_hidalgo_susceptibility_candidate
from shapely.geometry import Point, box, mapping, shape
from shapely.ops import unary_union


def _collection(geometry, **properties):
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": properties,
                "geometry": mapping(geometry),
            }
        ],
    }


@pytest.fixture
def gap_inputs(monkeypatch):
    """An approved miniature input set with independently known class locations."""
    boundary = _collection(box(0, 0, 12, 12))
    high = _collection(box(0, 0, 6, 12), county="Hidalgo")
    outer = _collection(box(0, 0, 9, 12), county="Hidalgo")
    historic = _collection(box(3, 3, 9, 9), ZONE_LABEL="C")
    identities = (
        (sources.BOUNDARY_SOURCE, 2023, boundary),
        (sources.TWDB_ONE_PERCENT_SOURCE, 2025, high),
        (sources.TWDB_POINT_TWO_PERCENT_SOURCE, 2025, outer),
        (sources.HISTORIC_FIRM_SOURCE, 1981, historic),
    )
    monkeypatch.setattr(
        sources,
        "FROZEN_SOURCE_MANIFEST",
        tuple(
            sources.FrozenSourceIdentity(name, vintage, sources._digest(payload))
            for name, vintage, payload in identities
        ),
    )
    stamped = [
        sources._stamp_source_contract(p, source=n, vintage=v) for n, v, p in identities
    ]
    return sources.HidalgoSusceptibilityInputs(*stamped)


def test_gap_classes_keep_twdb_precedence_and_do_not_replace_historic_low_zone(
    gap_inputs,
):
    candidate = build_hidalgo_susceptibility_candidate(gap_inputs)
    classes = {
        f["properties"]["relative_class"]: shape(f["geometry"])
        for f in candidate.geojson["features"]
    }
    assert classes["high"].contains(Point(1, 1))
    assert classes["moderate"].contains(Point(7, 1))
    assert classes["low"].contains(Point(10, 1))
    # This historic Zone C lies in both TWDB extents; it must remain excluded.
    assert not any(geometry.covers(Point(4, 4)) for geometry in classes.values())
    coverage = unary_union(list(classes.values()))
    assert coverage.area == pytest.approx(108)
    assert (
        coverage.symmetric_difference(
            box(0, 0, 12, 12).difference(box(3, 3, 9, 9))
        ).area
        < 1e-12
    )
    assert candidate.audit.inputs["historic_firm_gap_mask"]
    mask_role = candidate.validation["evidence_boundaries"][
        "historic_firm_coverage_mask"
    ]
    assert mask_role["role"] == "publication coverage mask only"


def test_uncategorized_historic_polygons_remain_covered_rather_than_white_gaps(
    gap_inputs, monkeypatch
):
    # Unknown zones render gray in the historic layer; only white gaps are filled.
    historic = _collection(box(3, 3, 9, 9), ZONE_LABEL="AREA NOT INCLUDED")
    identities = tuple(
        sources.FrozenSourceIdentity(
            identity.source, identity.vintage, sources._digest(historic)
        )
        if identity.source == sources.HISTORIC_FIRM_SOURCE
        else identity
        for identity in sources.FROZEN_SOURCE_MANIFEST
    )
    monkeypatch.setattr(sources, "FROZEN_SOURCE_MANIFEST", identities)
    historic = sources._stamp_source_contract(
        historic, source=sources.HISTORIC_FIRM_SOURCE, vintage=1981
    )
    candidate = build_hidalgo_susceptibility_candidate(
        replace(gap_inputs, historic_firm=historic)
    )
    assert not any(
        shape(f["geometry"]).covers(Point(4, 4)) for f in candidate.geojson["features"]
    )


def test_changed_historic_source_is_rejected_before_geometry_generation(gap_inputs):
    historic = copy.deepcopy(gap_inputs.historic_firm)
    historic["features"][0]["properties"]["ZONE_LABEL"] = "AE"
    with pytest.raises(sources.CandidateValidationError, match="provenance record"):
        build_hidalgo_susceptibility_candidate(
            replace(gap_inputs, historic_firm=historic)
        )
