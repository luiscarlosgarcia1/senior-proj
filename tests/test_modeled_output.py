"""Pipeline: modeled-output publication has one atomic map-layer seam."""

import json
import sqlite3

import pytest

from database import open_database
from fixture_db import _layer
from modeled_output import ModelRunAudit, ModeledLayerPublication, PublicationError, publish_modeled_output


def _publication(*, layer_id="hidalgo-susceptibility-v1", validation={"passed": True}):
    audit = ModelRunAudit.create(
        model_version="susceptibility-v1", county="hidalgo",
        inputs={"boundary": "sha256:county", "twdb": "sha256:extent"},
        parameters={"classes": ["high", "moderate", "low"]}, validation=validation,
    )
    layer = _layer(
        layer_id, '{"type":"FeatureCollection","features":[{"type":"Feature"}]}',
        position=42, title="Hidalgo modeled flood susceptibility (v1)",
        source="TWDB-anchored modeled output", feature_count=1,
    )
    source = {
        "id": f"layer:{layer_id}", "publisher": "Wayfinder", "dataset": layer["title"],
        "url": "https://example.test/twdb", "retrieved_at": "2026-11-11T00:00:00Z",
        "record_count": 1, "notes": "A modeled output.",
    }
    return ModeledLayerPublication(audit=audit, layer=layer, source=source)


def test_model_run_identity_is_deterministic_when_mapping_order_changes():
    first = ModelRunAudit.create(
        model_version="v1", county="hidalgo", inputs={"a": 1, "b": 2},
        parameters={"x": 3}, validation={"passed": True},
    )
    second = ModelRunAudit.create(
        model_version="v1", county="hidalgo", inputs={"b": 2, "a": 1},
        parameters={"x": 3}, validation={"passed": True},
    )
    assert (first.run_id, first.fingerprint) == (second.run_id, second.fingerprint)


def test_publish_persists_normal_layer_source_and_model_run_atomically(tmp_path):
    database = tmp_path / "modeled.sqlite3"
    publication = _publication()

    with open_database(database) as connection:
        publish_modeled_output(connection, publication)

    with open_database(database) as connection:
        layer = connection.execute("select id, feature_count from layers").fetchone()
        source = connection.execute("select id from data_sources").fetchone()
        run = connection.execute("select run_id, outcome_json from model_runs").fetchone()
    assert tuple(layer) == ("hidalgo-susceptibility-v1", 1)
    assert tuple(source) == ("layer:hidalgo-susceptibility-v1",)
    assert run[0] == publication.audit.run_id
    assert json.loads(run[1]) == {
        "layer_id": "hidalgo-susceptibility-v1", "source_id": "layer:hidalgo-susceptibility-v1",
        "status": "published", "tile_count": 0,
    }


def test_failed_preparation_leaves_existing_publication_untouched(tmp_path):
    database = tmp_path / "modeled.sqlite3"
    existing = _publication(layer_id="existing-modeled-layer")
    with open_database(database) as connection:
        publish_modeled_output(connection, existing)

    invalid = _publication(layer_id="replacement")
    invalid_source = dict(invalid.source)
    invalid_source["id"] = "layer:not-the-layer"
    invalid = ModeledLayerPublication(audit=invalid.audit, layer=invalid.layer, source=invalid_source)
    with pytest.raises(PublicationError, match="source id"):
        with open_database(database) as connection:
            publish_modeled_output(connection, invalid)

    with open_database(database) as connection:
        assert connection.execute("select id from layers").fetchall() == [("existing-modeled-layer",)]
        assert connection.execute("select run_id from model_runs").fetchall() == [(existing.audit.run_id,)]


def test_unvalidated_candidate_is_rejected_before_any_write(tmp_path):
    database = tmp_path / "modeled.sqlite3"
    with pytest.raises(PublicationError, match="passed validation"):
        with open_database(database) as connection:
            publish_modeled_output(connection, _publication(validation={"passed": False}))
    with open_database(database) as connection:
        assert connection.execute("select count(*) from layers").fetchone()[0] == 0


def test_late_database_failure_rolls_back_without_caller_transaction_wrapper(tmp_path):
    database = tmp_path / "modeled.sqlite3"
    publication = _publication()
    with open_database(database) as connection:
        publish_modeled_output(connection, publication)

    connection = sqlite3.connect(database)
    connection.execute(
        "CREATE TRIGGER reject_model_run BEFORE INSERT ON model_runs "
        "BEGIN SELECT RAISE(ABORT, 'model run rejected'); END"
    )
    try:
        with pytest.raises(sqlite3.IntegrityError, match="model run rejected"):
            publish_modeled_output(connection, publication)
        connection.commit()
    finally:
        connection.close()

    with open_database(database) as connection:
        assert connection.execute("select id from layers").fetchall() == [(publication.layer["id"],)]
        assert connection.execute("select run_id from model_runs").fetchall() == [(publication.audit.run_id,)]
