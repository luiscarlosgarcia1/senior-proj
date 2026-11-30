"""The atomic publication boundary for validated modeled map outputs.

Candidate construction stays outside this module.  A candidate supplies a
deterministic audit record and fully prepared ordinary map-layer artifacts;
this boundary validates that complete package before changing SQLite.  It then
writes the layer, optional tiles, source record, and audit row in the caller's
single database transaction.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


LAYER_COLUMNS = (
    "id", "position", "title", "description", "source", "vintage", "hazard_type", "coverage",
    "limitation", "source_url", "visualizations_json", "layer_group", "panel_row", "row_label",
    "short_label", "legend_json", "parts_json", "delivery", "tiles_hash", "feature_count",
    "geojson_gzip", "etag",
)
SOURCE_COLUMNS = ("id", "publisher", "dataset", "url", "retrieved_at", "record_count", "notes")
TILE_COLUMNS = ("layer_id", "z", "x", "y", "data")


class PublicationError(ValueError):
    """A package did not satisfy the modeled-output publication contract."""


def _canonical_json(value: Mapping[str, Any]) -> str:
    """Stable JSON for fingerprints and persisted audit fields."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


@dataclass(frozen=True)
class ModelRunAudit:
    """Traceable, deterministic information about one modeled candidate run."""

    run_id: str
    fingerprint: str
    model_version: str
    county: str
    inputs: Mapping[str, Any]
    parameters: Mapping[str, Any]
    validation: Mapping[str, Any]

    @classmethod
    def create(
        cls,
        *,
        model_version: str,
        county: str,
        inputs: Mapping[str, Any],
        parameters: Mapping[str, Any],
        validation: Mapping[str, Any],
    ) -> "ModelRunAudit":
        identity = _canonical_json({
            "model_version": model_version,
            "county": county,
            "inputs": inputs,
            "parameters": parameters,
        })
        fingerprint = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        return cls(
            run_id=f"model-run-{fingerprint[:24]}", fingerprint=fingerprint,
            model_version=model_version, county=county, inputs=dict(inputs),
            parameters=dict(parameters), validation=dict(validation),
        )


@dataclass(frozen=True)
class ModeledLayerPublication:
    """All artifacts that must appear together for one modeled candidate."""

    audit: ModelRunAudit
    layer: Mapping[str, Any]
    source: Mapping[str, Any]
    tiles: Sequence[Mapping[str, Any]] = ()


def _require_columns(name: str, row: Mapping[str, Any], columns: tuple[str, ...]) -> None:
    missing = [column for column in columns if column not in row]
    extra = [column for column in row if column not in columns]
    if missing or extra:
        detail = []
        if missing:
            detail.append(f"missing {', '.join(missing)}")
        if extra:
            detail.append(f"unexpected {', '.join(extra)}")
        raise PublicationError(f"{name} has {'; '.join(detail)}")


def _prepared(publication: ModeledLayerPublication) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Copy and fully validate every write before the first SQL statement."""
    audit, layer, source = publication.audit, dict(publication.layer), dict(publication.source)
    if not audit.run_id or not audit.fingerprint:
        raise PublicationError("model run needs a deterministic identity")
    expected = ModelRunAudit.create(
        model_version=audit.model_version, county=audit.county, inputs=audit.inputs,
        parameters=audit.parameters, validation=audit.validation,
    )
    if (audit.run_id, audit.fingerprint) != (expected.run_id, expected.fingerprint):
        raise PublicationError("model run identity does not match its deterministic inputs")
    if audit.validation.get("passed") is not True:
        raise PublicationError("only a candidate with passed validation can be published")
    _require_columns("layer", layer, LAYER_COLUMNS)
    _require_columns("source", source, SOURCE_COLUMNS)
    if source["id"] != f"layer:{layer['id']}":
        raise PublicationError("source id must be layer:<layer id>")
    if layer["feature_count"] < 1:
        raise PublicationError("modeled layer must contain at least one feature")
    tiles = [dict(tile) for tile in publication.tiles]
    for tile in tiles:
        _require_columns("tile", tile, TILE_COLUMNS)
        if tile["layer_id"] != layer["id"]:
            raise PublicationError("every tile must belong to the published layer")
    return layer, source, tiles


def publish_modeled_output(connection: sqlite3.Connection, publication: ModeledLayerPublication) -> None:
    """Publish one validated candidate through ordinary map-layer storage.

    A savepoint makes the complete replacement atomic even when a caller uses
    a plain SQLite connection and handles a database error before committing
    its outer transaction.  Preparation still finishes before the first write.
    """
    layer, source, tiles = _prepared(publication)
    audit = publication.audit
    outcome = {
        "status": "published", "layer_id": layer["id"], "source_id": source["id"],
        "tile_count": len(tiles),
    }
    audit_values = (
        audit.run_id, audit.fingerprint, audit.model_version, audit.county,
        _canonical_json(audit.inputs), _canonical_json(audit.parameters),
        _canonical_json(audit.validation), _canonical_json(outcome),
    )
    connection.execute("SAVEPOINT publish_modeled_output")
    try:
        existing_audits = connection.execute(
            "SELECT run_id, fingerprint, model_version, county, inputs_json, parameters_json, "
            "validation_json, outcome_json FROM model_runs WHERE run_id = ? OR fingerprint = ?",
            (audit.run_id, audit.fingerprint),
        ).fetchall()
        if existing_audits and (
            len(existing_audits) != 1 or tuple(existing_audits[0]) != audit_values
        ):
            raise PublicationError("existing model run does not match this immutable audit")
        connection.execute("DELETE FROM layer_tiles WHERE layer_id = ?", (layer["id"],))
        connection.execute("DELETE FROM layers WHERE id = ?", (layer["id"],))
        connection.execute(
            f"INSERT INTO layers ({', '.join(LAYER_COLUMNS)}) VALUES ({', '.join(':' + column for column in LAYER_COLUMNS)})",
            layer,
        )
        if tiles:
            connection.executemany(
                f"INSERT INTO layer_tiles ({', '.join(TILE_COLUMNS)}) VALUES ({', '.join(':' + column for column in TILE_COLUMNS)})",
                tiles,
            )
        connection.execute("INSERT OR REPLACE INTO data_sources (id, publisher, dataset, url, retrieved_at, record_count, notes) "
                           "VALUES (:id, :publisher, :dataset, :url, :retrieved_at, :record_count, :notes)", source)
        if not existing_audits:
            connection.execute(
                "INSERT INTO model_runs (run_id, fingerprint, model_version, county, inputs_json, parameters_json, validation_json, outcome_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                audit_values,
            )
    except BaseException:
        connection.execute("ROLLBACK TO SAVEPOINT publish_modeled_output")
        connection.execute("RELEASE SAVEPOINT publish_modeled_output")
        raise
    else:
        connection.execute("RELEASE SAVEPOINT publish_modeled_output")
