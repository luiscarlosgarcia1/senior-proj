"""Pipeline: ordinary map-layer publication remains compatible with modeled runs."""

import sqlite3
import subprocess

import build_all
import build_layers
from database import MapLayer, open_database, record_sources, replace_table
from fixture_db import _layer
from publish_hidalgo_susceptibility import LAYER_ID, publish_hidalgo_susceptibility


def test_ordinary_layer_build_replaces_layers_tiles_and_layer_sources(tmp_path, monkeypatch):
    """The established builder still owns its three normal publication tables."""
    database = tmp_path / "layers.sqlite3"
    with open_database(database) as connection:
        replace_table(connection, "layers", [_layer("stale-layer")])
        replace_table(connection, "layer_tiles", [
            {"layer_id": "stale-layer", "z": 0, "x": 0, "y": 0, "data": b"stale"},
        ])
        record_sources(connection, [
            {"id": "layer:stale-layer", "publisher": "Old publisher", "dataset": "Old layer",
             "url": None, "retrieved_at": None, "record_count": 1, "notes": None},
            {"id": "unrelated-source", "publisher": "Kept", "dataset": "Other data",
             "url": None, "retrieved_at": None, "record_count": 1, "notes": None},
        ])

    monkeypatch.setattr(
        build_layers,
        "BUILDERS",
        {"fema-nfhl": lambda: MapLayer('{"type":"FeatureCollection","features":[{"type":"Feature"}]}', 1)},
    )

    build_layers.main(database)

    with sqlite3.connect(database) as connection:
        assert connection.execute("select id, feature_count from layers").fetchall() == [("fema-nfhl", 1)]
        assert connection.execute("select * from layer_tiles").fetchall() == []
        assert connection.execute("select id, record_count from data_sources order by id").fetchall() == [
            ("layer:fema-nfhl", 1),
            ("unrelated-source", 1),
        ]


def test_standard_rebuild_restores_modeled_susceptibility_after_ordinary_layer_reset(tmp_path, monkeypatch):
    """The canonical rebuild keeps model-run audit and public layer artifacts together."""
    database = tmp_path / "rebuild.sqlite3"
    candidate = publish_hidalgo_susceptibility(database)
    monkeypatch.setattr(build_all, "DATABASE", database)
    monkeypatch.setattr(
        build_layers,
        "BUILDERS",
        {"fema-nfhl": lambda: MapLayer('{"type":"FeatureCollection","features":[{"type":"Feature"}]}', 1)},
    )

    def run_step(command, **_):
        if command[-1] == "pipeline/build_layers.py":
            build_layers.main(database)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(build_all.subprocess, "run", run_step)

    build_all.main()

    with sqlite3.connect(database) as connection:
        assert connection.execute("select id from layers where id = ?", (LAYER_ID,)).fetchall() == [(LAYER_ID,)]
        assert connection.execute("select id from data_sources where id = ?", (f"layer:{LAYER_ID}",)).fetchall() == [
            (f"layer:{LAYER_ID}",)
        ]
        assert connection.execute("select run_id from model_runs").fetchall() == [(candidate.audit.run_id,)]
        assert connection.execute("select count(*) from layer_tiles where layer_id = ?", (LAYER_ID,)).fetchone() == (0,)
