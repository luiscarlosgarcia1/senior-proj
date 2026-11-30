"""Publish the validated Hidalgo susceptibility v2 candidate as a normal layer.

The candidate module owns classification and the modeled-output module owns the
atomic persistence boundary.  This adapter is intentionally small: it turns a
valid candidate into the same ``layers`` and ``layer_tiles`` artifacts that the
existing API already serves.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

import layer_tiles
from database import open_database
from hidalgo_susceptibility import (
    MODEL_VERSION,
    SusceptibilityCandidate,
    build_hidalgo_susceptibility_candidate,
)
from modeled_output import (
    ModeledLayerPublication,
    PublicationError,
    publish_modeled_output,
)
from paths import DATABASE
from susceptibility_inputs import frozen_hidalgo_inputs

# The map-facing layer identity is stable across model versions.  The model
# version belongs in its title, audit, and per-feature provenance instead.
LAYER_ID = "hidalgo-modeled-susceptibility"
SOURCE_URL = "https://www.twdb.texas.gov/flood/science/floodplain-dataset.asp"


def _canonical_candidate_geojson(geojson: Any) -> str:
    """Serialize a candidate output independently of map-layer enrichment."""
    return json.dumps(geojson, sort_keys=True, separators=(",", ":"))


def _require_valid_candidate(candidate: SusceptibilityCandidate) -> None:
    """Bind a publish request to the deterministic, validated v2 output.

    The publication boundary must not treat an audit's ``passed`` flag as a
    transferable authorization.  Rebuilding from the immutable frozen inputs
    proves that both the audit and GeoJSON are the output that passed v2's
    county coverage, class, and geometry validation.
    """
    if candidate.audit.model_version != MODEL_VERSION:
        raise PublicationError(
            "candidate model version is not Hidalgo susceptibility v2"
        )
    if candidate.audit.validation.get("passed") is not True:
        raise PublicationError(
            "only a validated susceptibility candidate can be published"
        )
    if candidate.validation != candidate.audit.validation:
        raise PublicationError("candidate validation does not match its audit record")
    contextual_evidence = candidate.audit.inputs.get("contextual_evidence")
    if not isinstance(contextual_evidence, dict):
        raise PublicationError(
            "candidate audit is missing its contextual evidence record"
        )
    expected = build_hidalgo_susceptibility_candidate(
        frozen_hidalgo_inputs(), contextual_evidence=contextual_evidence
    )
    if candidate.audit != expected.audit:
        raise PublicationError("candidate audit does not match the validated v2 run")
    if _canonical_candidate_geojson(candidate.geojson) != _canonical_candidate_geojson(
        expected.geojson
    ):
        raise PublicationError("candidate output does not match the validated v2 run")


def _canonical_geojson(candidate: SusceptibilityCandidate) -> str:
    """Add the publication provenance required on every normal-layer feature."""
    features = candidate.geojson.get("features")
    if not isinstance(features, list) or not features:
        raise PublicationError("candidate must contain publishable GeoJSON features")
    published = []
    for feature in features:
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise PublicationError("candidate must contain GeoJSON features")
        properties = feature.get("properties")
        if not isinstance(properties, dict) or not feature.get("geometry"):
            raise PublicationError(
                "candidate feature must have properties and geometry"
            )
        required = {
            "county_slug",
            "county",
            "source",
            "original_category",
            "relative_class",
        }
        if missing := required.difference(properties):
            raise PublicationError(
                f"candidate feature is missing canonical properties: {', '.join(sorted(missing))}"
            )
        published.append(
            {
                **feature,
                "properties": {
                    **properties,
                    "model_run_id": candidate.audit.run_id,
                    "model_version": candidate.audit.model_version,
                },
            }
        )
    return json.dumps(
        {"type": "FeatureCollection", "features": published},
        sort_keys=True,
        separators=(",", ":"),
    )


def _layer_row(geojson: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Build an ordinary map-layer row and, when needed, ordinary vector tiles."""
    encoded = geojson.encode("utf-8")
    compressed = gzip.compress(encoded, mtime=0)
    delivery = layer_tiles.delivery_for(len(compressed))
    layer = {
        "id": LAYER_ID,
        # The two TWDB frequency rows occupy positions 3 and 4 and must stay
        # consecutive so the sidebar can render their shared row. Keep this
        # modeled layer in the next unique slot.
        "position": 5,
        "title": "Hidalgo modeled flood susceptibility (v2)",
        "description": "A TWDB-anchored classification filling only the gaps in Hidalgo historic flood zones (1981 FIRM), derived from the 1% and 0.2% modeled extents.",
        "source": "Wayfinder modeled output anchored to TWDB 2025 cursory floodplain",
        "vintage": "v2; TWDB 2025 inputs",
        "hazard_type": "modeled flood susceptibility (non-regulatory)",
        "coverage": "Hidalgo County historic FIRM coverage gaps only",
        "limitation": "A planning-context classification, not a property-level flood determination, flood-depth estimate, annual-probability update, certification, routing tool, or insurance decision.",
        "source_url": SOURCE_URL,
        "visualizations_json": "[]",
        "layer_group": "hazard",
        "panel_row": LAYER_ID,
        "row_label": "Hidalgo modeled flood susceptibility (v2)",
        "short_label": "Hidalgo susceptibility (v2)",
        "legend_json": json.dumps({"shape": "sev", "color": "sev-high"}),
        "parts_json": json.dumps(
            [
                {
                    "id": "high",
                    "label": "High",
                    "filter": ["==", "relative_class", "high"],
                    "color": "sev-high",
                },
                {
                    "id": "moderate",
                    "label": "Moderate",
                    "filter": ["==", "relative_class", "moderate"],
                    "color": "sev-mod",
                },
                {
                    "id": "low",
                    "label": "Low",
                    "filter": ["==", "relative_class", "low"],
                    "color": "sev-low",
                },
            ]
        ),
        "delivery": delivery,
        "tiles_hash": None,
        "feature_count": len(json.loads(geojson)["features"]),
        "geojson_gzip": compressed,
        "etag": hashlib.sha256(encoded).hexdigest()[:32],
    }
    if delivery != "tiles":
        return layer, []
    with tempfile.TemporaryDirectory() as workdir:
        cut = layer_tiles.cut_tiles(LAYER_ID, geojson, Path(workdir))
    layer["tiles_hash"] = layer["etag"][:12]
    return layer, [
        {"layer_id": LAYER_ID, "z": z, "x": x, "y": y, "data": data}
        for z, x, y, data in cut
    ]


def modeled_publication(candidate: SusceptibilityCandidate) -> ModeledLayerPublication:
    """Prepare one validated candidate for the canonical atomic publish seam."""
    _require_valid_candidate(candidate)
    geojson = _canonical_geojson(candidate)
    layer, tiles = _layer_row(geojson)
    # The source card is the reader-facing provenance surface. Keep the
    # deterministic successful run visible there alongside the v2 and TWDB
    # input vintage, rather than requiring a property-level interpretation.
    layer["vintage"] = (
        f"{candidate.audit.model_version}; run {candidate.audit.run_id}; TWDB 2025 inputs"
    )
    source = {
        "id": f"layer:{LAYER_ID}",
        "publisher": "Wayfinder (TWDB-anchored modeled output)",
        "dataset": layer["title"],
        "url": SOURCE_URL,
        "retrieved_at": None,
        "record_count": layer["feature_count"],
        "notes": f"Modeled Hidalgo output; model version {candidate.audit.model_version}; successful model run {candidate.audit.run_id}; classification inputs are TWDB 2025 cursory extents; the displayed 1981 FIRM coverage is used only to mask publication to its gaps.",
    }
    return ModeledLayerPublication(
        audit=candidate.audit, layer=layer, source=source, tiles=tiles
    )


def publish_hidalgo_susceptibility(
    database: Path = DATABASE, candidate: SusceptibilityCandidate | None = None
) -> SusceptibilityCandidate:
    """Atomically publish v2 through the standard layer, tile, and API path."""
    candidate = candidate or build_hidalgo_susceptibility_candidate(
        frozen_hidalgo_inputs()
    )
    with open_database(database) as connection:
        publish_modeled_output(connection, modeled_publication(candidate))
    return candidate


if __name__ == "__main__":
    published = publish_hidalgo_susceptibility()
    print(f"published {LAYER_ID} from {published.audit.run_id}")
