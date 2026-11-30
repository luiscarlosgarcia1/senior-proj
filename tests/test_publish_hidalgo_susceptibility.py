"""Susceptibility v2 uses the normal persisted layer and API contracts."""

import gzip
import json
from dataclasses import replace

import pytest
from database import open_database
from hidalgo_susceptibility import (
    build_hidalgo_susceptibility_candidate,
)
from modeled_output import ModelRunAudit, PublicationError
from publish_hidalgo_susceptibility import (
    LAYER_ID,
    modeled_publication,
    publish_hidalgo_susceptibility,
)
from susceptibility_inputs import frozen_hidalgo_inputs


def test_publish_persists_standard_layer_source_and_successful_run(tmp_path):
    assert LAYER_ID == "hidalgo-modeled-susceptibility"
    database = tmp_path / "susceptibility.sqlite3"
    candidate = publish_hidalgo_susceptibility(database)

    with open_database(database) as connection:
        layer = connection.execute(
            "select position, delivery, feature_count, geojson_gzip, vintage from layers where id = ?",
            (LAYER_ID,),
        ).fetchone()
        source = connection.execute(
            "select publisher, notes from data_sources where id = ?",
            (f"layer:{LAYER_ID}",),
        ).fetchone()
        run = connection.execute(
            "select run_id, outcome_json from model_runs"
        ).fetchone()

    assert layer[:3] == (5, "geojson", 3)
    features = json.loads(gzip.decompress(layer[3]))["features"]
    assert {feature["properties"]["relative_class"] for feature in features} == {
        "high",
        "moderate",
        "low",
    }
    assert all(feature["properties"]["county"] == "Hidalgo" for feature in features)
    assert all(
        feature["properties"]["model_run_id"] == candidate.audit.run_id
        for feature in features
    )
    assert all(
        feature["properties"]["model_version"] == candidate.audit.model_version
        for feature in features
    )
    assert (
        layer[4]
        == f"{candidate.audit.model_version}; run {candidate.audit.run_id}; TWDB 2025 inputs"
    )
    assert source[0] == "Wayfinder (TWDB-anchored modeled output)"
    assert candidate.audit.run_id in source[1]
    assert run[0] == candidate.audit.run_id
    assert json.loads(run[1])["layer_id"] == LAYER_ID


def test_published_run_preserves_evidence_boundaries_and_upgrade_guardrails(tmp_path):
    database = tmp_path / "susceptibility.sqlite3"
    candidate = build_hidalgo_susceptibility_candidate(
        frozen_hidalgo_inputs(),
        contextual_evidence={
            "drainage": ["drainage inventory"],
            "infrastructure": ["asset inventory"],
            "historic_firm": ["1981 FIRM"],
            "historical_flood": ["2018 community flood account"],
            "mapped_events": ["2018 event map"],
            "reports": ["flood report"],
        },
    )
    publish_hidalgo_susceptibility(database, candidate)

    with open_database(database) as connection:
        inputs_json, validation_json = connection.execute(
            "select inputs_json, validation_json from model_runs where run_id = ?",
            (candidate.audit.run_id,),
        ).fetchone()

    boundaries = json.loads(inputs_json)["evidence_boundaries"]
    validation = json.loads(validation_json)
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
    assert boundaries["mapped_events"]["records"] == ["2018 event map"]
    assert "predictive training truth" in boundaries["historic_firm"]["prohibited_use"]
    assert "predictive accuracy" in boundaries["mapped_events"]["prohibited_use"]
    assert validation["supervised_upgrade_prerequisites"] == [
        "authoritative terrain and flow inputs",
        "current land-cover or imperviousness inputs",
        "relevant authoritative asset data",
        "documented input semantics and licensing",
        "independent spatially explicit holdouts",
    ]
    assert validation["learned_component_evaluation"] == (
        "Report spatially blocked and event-held-out results."
    )


def test_republishing_the_same_deterministic_candidate_is_idempotent(tmp_path):
    database = tmp_path / "susceptibility.sqlite3"
    first = publish_hidalgo_susceptibility(database)
    second = publish_hidalgo_susceptibility(database)

    assert second.audit == first.audit
    with open_database(database) as connection:
        assert connection.execute(
            "select run_id, fingerprint from model_runs"
        ).fetchall() == [(first.audit.run_id, first.audit.fingerprint)]
        assert connection.execute(
            "select id from layers where id = ?", (LAYER_ID,)
        ).fetchall() == [(LAYER_ID,)]


def test_invalid_candidate_preserves_previous_publication_and_successful_run(tmp_path):
    database = tmp_path / "susceptibility.sqlite3"
    valid = publish_hidalgo_susceptibility(database)
    invalid_audit = ModelRunAudit.create(
        model_version=valid.audit.model_version,
        county=valid.audit.county,
        inputs=valid.audit.inputs,
        parameters=valid.audit.parameters,
        validation={"passed": False},
    )
    invalid = replace(valid, audit=invalid_audit)

    with pytest.raises(PublicationError, match="validated susceptibility candidate"):
        publish_hidalgo_susceptibility(database, invalid)

    with open_database(database) as connection:
        assert connection.execute(
            "select id from layers where id = ?", (LAYER_ID,)
        ).fetchall() == [(LAYER_ID,)]
        assert connection.execute(
            "select id from data_sources where id = ?", (f"layer:{LAYER_ID}",)
        ).fetchall() == [(f"layer:{LAYER_ID}",)]
        assert connection.execute("select run_id from model_runs").fetchall() == [
            (valid.audit.run_id,)
        ]


def test_mutated_candidate_output_preserves_previous_publication_and_successful_run(
    tmp_path,
):
    database = tmp_path / "susceptibility.sqlite3"
    valid = publish_hidalgo_susceptibility(database)
    mutated_geojson = json.loads(json.dumps(valid.geojson))
    mutated_geojson["features"][0]["geometry"] = {
        "type": "Polygon",
        "coordinates": [[[-99.0, 27.0], [-98.9, 27.0], [-98.9, 27.1], [-99.0, 27.0]]],
    }
    invalid = replace(valid, geojson=mutated_geojson)

    with pytest.raises(
        PublicationError, match="output does not match the validated v2 run"
    ):
        publish_hidalgo_susceptibility(database, invalid)

    with open_database(database) as connection:
        persisted = json.loads(
            gzip.decompress(
                connection.execute(
                    "select geojson_gzip from layers where id = ?", (LAYER_ID,)
                ).fetchone()[0]
            )
        )
        assert (
            persisted["features"][0]["geometry"]
            == valid.geojson["features"][0]["geometry"]
        )
        assert connection.execute("select run_id from model_runs").fetchall() == [
            (valid.audit.run_id,)
        ]


def test_published_layer_uses_existing_layer_list_and_geojson_api_contracts(
    tmp_path, make_client
):
    database = tmp_path / "susceptibility.sqlite3"
    candidate = publish_hidalgo_susceptibility(database)
    client = make_client(database)

    layer = next(
        layer
        for group in client.get("/api/v1/layers").json()["groups"]
        if group["id"] == "hazard"
        for layer in group["layers"]
        if layer["id"] == LAYER_ID
    )
    assert (layer["delivery"], layer["url"]) == (
        "geojson",
        f"/api/v1/layers/{LAYER_ID}.geojson",
    )
    assert (
        layer["source"]
        == "Wayfinder modeled output anchored to TWDB 2025 cursory floodplain"
    )

    response = client.get(layer["url"], headers={"Accept-Encoding": "identity"})
    assert response.status_code == 200
    features = response.json()["features"]
    assert all(
        feature["properties"]["model_run_id"] == candidate.audit.run_id
        for feature in features
    )


def test_large_publication_uses_standard_vector_tiles(
    monkeypatch, tmp_path, make_client
):
    candidate = build_hidalgo_susceptibility_candidate(frozen_hidalgo_inputs())
    monkeypatch.setattr(
        "publish_hidalgo_susceptibility.layer_tiles.delivery_for", lambda _: "tiles"
    )
    tile_data = gzip.compress(b"tile")
    monkeypatch.setattr(
        "publish_hidalgo_susceptibility.layer_tiles.cut_tiles",
        lambda *_: [(7, 1, 2, tile_data)],
    )

    database = tmp_path / "tiled-susceptibility.sqlite3"
    publish_hidalgo_susceptibility(database, candidate)
    publication = modeled_publication(candidate)

    assert publication.layer["delivery"] == "tiles"
    assert publication.layer["tiles_hash"] == publication.layer["etag"][:12]
    assert publication.tiles == [
        {"layer_id": LAYER_ID, "z": 7, "x": 1, "y": 2, "data": tile_data}
    ]
    with make_client(database).stream(
        "GET", f"/api/v1/tiles/{LAYER_ID}/7/1/2.pbf"
    ) as response:
        assert response.status_code == 200
        assert gzip.decompress(b"".join(response.iter_raw())) == b"tile"
